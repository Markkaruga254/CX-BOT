import re
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from uuid import uuid4

from sqlalchemy import func, or_, select

from app.db.database import Database
from app.db.models import (
    AgencyKnowledge,
    ApprovalRequest,
    AuditEvent,
    Conversation,
    ConversationAssignmentEvent,
    FollowUp,
    Lead,
    Message,
    Opportunity,
    ReplyDraft,
    StaffMember,
    StaffTeamMembership,
)
from app.db.repository import ConversationRepository
from app.integrations.telegram import TelegramUpdate
from app.services.approval_service import (
    ApprovalError,
    ApprovalService,
    StaffAuthorizationError,
)
from app.services.outbound_dispatcher import OutboundMessageDispatcher


class StaffTelegramHandler:
    """Small command-based staff inbox and approval workflow inside Telegram."""

    def __init__(
        self,
        *,
        database: Database,
        dispatcher: OutboundMessageDispatcher,
    ) -> None:
        self._database = database
        self._dispatcher = dispatcher

    async def handle(self, update: TelegramUpdate) -> str:
        message = update.message
        if message is None or message.from_user is None or message.text is None:
            return "I could not read that staff command."

        parts = message.text.strip().split()
        if not parts:
            return self._help_text()
        command = parts[0].split("@", maxsplit=1)[0].lower()

        try:
            async with self._database.sessions() as session:
                staff = await ConversationRepository(session).get_active_staff(
                    message.from_user.id
                )
                if staff is None:
                    raise StaffAuthorizationError(
                        "This Telegram account is not provisioned as active staff."
                    )

                if command in {"/start", "/help"}:
                    return self._help_text()
                if command == "/dashboard":
                    return await self._dashboard(session, staff)
                if command in {"/customers", "/customer-inbox"}:
                    return await self._customer_inbox(session, staff)
                if command == "/conversation":
                    if len(parts) != 2:
                        return "Usage: /conversation <conversation-id>"
                    return await self._conversation_detail(session, staff, parts[1])
                if command == "/assign-conversation":
                    if staff.role != "admin" and not staff.role.endswith("_manager"):
                        raise StaffAuthorizationError(
                            "Only an admin or team manager can assign conversations."
                        )
                    if len(parts) != 3:
                        return "Usage: /assign-conversation <conversation-id> <staff-id>"
                    return await self._assign_conversation(
                        session, staff, parts[1], parts[2]
                    )
                if command == "/inbox":
                    return await self._inbox(session, staff.role)
                if command == "/leads":
                    self._require_sales(staff.role)
                    return await self._leads(session, staff, parts[1] if len(parts) > 1 else None)
                if command == "/assign-lead":
                    if staff.role not in {"admin", "sales_manager"}:
                        raise StaffAuthorizationError(
                            "Only an admin or sales manager can assign leads."
                        )
                    if len(parts) != 3:
                        return "Usage: /assign-lead <lead-id> <staff-id>"
                    return await self._assign_lead(session, staff, parts[1], parts[2])
                if command == "/lead":
                    self._require_sales(staff.role)
                    if len(parts) != 2:
                        return "Usage: /lead <lead-id>"
                    return await self._lead_detail(session, staff, parts[1])
                if command == "/pipeline":
                    self._require_sales(staff.role)
                    return await self._pipeline(session, staff)
                if command == "/followups":
                    self._require_sales(staff.role)
                    return await self._followups(session, staff)
                if command == "/knowledge":
                    return await self._knowledge(session, staff.role)
                if command == "/propose-knowledge":
                    self._require_sales(staff.role)
                    return await self._propose_knowledge(session, staff, message.text)
                if command == "/verify-knowledge":
                    if staff.role != "admin":
                        raise StaffAuthorizationError(
                            "Only admin staff can verify agency knowledge."
                        )
                    if len(parts) != 2:
                        return "Usage: /verify-knowledge <knowledge-id>"
                    return await self._verify_knowledge(session, staff, parts[1])
                if command == "/archive-knowledge":
                    if staff.role != "admin":
                        raise StaffAuthorizationError(
                            "Only admin staff can archive agency knowledge."
                        )
                    if len(parts) != 2:
                        return "Usage: /archive-knowledge <knowledge-id>"
                    return await self._archive_knowledge(session, staff, parts[1])
                if command == "/propose-followup":
                    self._require_sales(staff.role)
                    return await self._propose_followup(session, staff, message.text)
                if command == "/propose-opportunity":
                    self._require_sales(staff.role)
                    return await self._propose_opportunity(session, staff, message.text)
                if command == "/approve":
                    if len(parts) != 2:
                        return "Usage: /approve <request-id>"
                    request = await self._find_request(session, parts[1])
                    reviewed = await ApprovalService(session).review(
                        request_id=request.id,
                        telegram_user_id=message.from_user.id,
                        approve=True,
                    )
                    outbox_id = (reviewed.execution_result or {}).get("outbox_id")
                    action_type = reviewed.action_type
                    status = reviewed.status
                elif command == "/reject":
                    if len(parts) < 3:
                        return "Usage: /reject <request-id> <reason>"
                    request = await self._find_request(session, parts[1])
                    reason = " ".join(parts[2:]).strip()
                    reviewed = await ApprovalService(session).review(
                        request_id=request.id,
                        telegram_user_id=message.from_user.id,
                        approve=False,
                        rejection_reason=reason,
                    )
                    return f"Rejected {reviewed.action_type} ({reviewed.id[:8]})."
                else:
                    return self._help_text()
        except (ApprovalError, StaffAuthorizationError, ValueError, LookupError) as exc:
            return f"Could not complete that action: {exc}"

        if action_type == "reply.send" and outbox_id:
            delivery_status = await self._dispatcher.dispatch(outbox_id)
            if delivery_status == "sent":
                return f"Reply approved and sent to the customer ({reviewed.id[:8]})."
            if delivery_status in {"unknown", "sending"}:
                return (
                    f"Reply approved, but Telegram delivery is {delivery_status}. "
                    "Do not retry automatically; check the customer chat first."
                )
            if delivery_status == "failed":
                return (
                    f"Reply approved, but Telegram rejected delivery ({reviewed.id[:8]}). "
                    "The draft is marked failed."
                )
            if delivery_status == "cancelled":
                return "Reply was not sent because a newer customer message made it stale."
            return f"Reply approval recorded; outbox status: {delivery_status}."

        if status == "executed":
            return f"Approved and completed {action_type} ({reviewed.id[:8]})."
        return f"Approved {action_type} ({reviewed.id[:8]})."

    async def _dashboard(self, session, staff) -> str:
        visible_staff_ids = await self._visible_staff_ids(session, staff)
        lead_query = select(Lead.id)
        conversation_query = select(Conversation.id)
        follow_up_query = select(FollowUp.id).where(FollowUp.status == "pending")
        if visible_staff_ids is not None:
            lead_query = lead_query.where(
                or_(
                    Lead.assigned_to_staff_id.in_(visible_staff_ids),
                    (Lead.assigned_to_staff_id.is_(None) & (Lead.intent == "buying")),
                )
            )
            conversation_query = conversation_query.where(
                Conversation.assigned_to_staff_id.in_(visible_staff_ids)
            )
            follow_up_query = follow_up_query.join(
                Lead, Lead.id == FollowUp.lead_id
            ).where(Lead.assigned_to_staff_id.in_(visible_staff_ids))
        lead_count = await session.scalar(
            select(func.count()).select_from(Lead).where(Lead.id.in_(lead_query))
        )
        conversation_count = await session.scalar(
            select(func.count()).select_from(Conversation).where(
                Conversation.id.in_(conversation_query)
            )
        )
        follow_up_count = await session.scalar(
            select(func.count()).select_from(FollowUp).where(
                FollowUp.id.in_(follow_up_query)
            )
        )
        return (
            f"CX-BOT staff dashboard — {staff.display_name}\n"
            f"Role: {staff.role.replace('_', ' ').title()}\n"
            f"Assigned customer conversations: {conversation_count or 0}\n"
            f"Assigned leads: {lead_count or 0}\n"
            f"Pending follow-ups: {follow_up_count or 0}\n\n"
            "Use /customers for your customer inbox, /leads for CRM leads, "
            "or /inbox for pending approvals."
        )

    async def _customer_inbox(self, session, staff) -> str:
        query = select(Conversation).order_by(Conversation.updated_at.desc()).limit(10)
        visible_staff_ids = await self._visible_staff_ids(session, staff)
        if visible_staff_ids is not None:
            query = query.where(Conversation.assigned_to_staff_id.in_(visible_staff_ids))
        conversations = (await session.scalars(query)).all()
        if not conversations:
            return "Your assigned customer inbox is clear."
        lines = ["Assigned customer conversations (most recently active first):"]
        for conversation in conversations:
            name = conversation.first_name or conversation.username or "Telegram customer"
            latest = await session.scalar(
                select(Message.text)
                .where(Message.conversation_id == conversation.id)
                .order_by(Message.sent_at.desc())
                .limit(1)
            )
            lines.append(
                f"{conversation.id[:8]} · {self._preview(name, 35)} "
                f"[{conversation.status}] — {self._preview(latest or 'No message text', 75)}"
            )
        lines.append("Use /conversation <id> to inspect a conversation.")
        return "\n".join(lines)[:3800]

    async def _conversation_detail(self, session, staff, prefix: str) -> str:
        if not re.fullmatch(r"[0-9a-fA-F-]{8,36}", prefix):
            raise ValueError("Conversation ID must be at least 8 hexadecimal characters.")
        matches = (
            await session.scalars(
                select(Conversation).where(Conversation.id.like(f"{prefix}%"))
            )
        ).all()
        if not matches:
            raise LookupError("Conversation was not found.")
        if len(matches) > 1:
            raise ValueError("Conversation ID prefix is ambiguous; use more characters.")
        conversation = matches[0]
        visible_staff_ids = await self._visible_staff_ids(session, staff)
        if (
            visible_staff_ids is not None
            and conversation.assigned_to_staff_id not in visible_staff_ids
        ):
            raise LookupError("Conversation was not found in your assigned workload.")
        messages = (
            await session.scalars(
                select(Message)
                .where(Message.conversation_id == conversation.id)
                .order_by(Message.sent_at.desc())
                .limit(8)
            )
        ).all()
        name = conversation.first_name or conversation.username or "Telegram customer"
        lines = [
            f"Conversation {conversation.id[:8]} — {conversation.status}",
            f"Customer: {name}",
            f"Telegram user ID: {conversation.external_user_id or 'Unavailable'}",
            "",
            "Recent messages (newest first):",
        ]
        for item in messages:
            direction = "Customer" if item.direction == "inbound" else "CX-BOT"
            lines.append(f"{direction}: {self._preview(item.text or '[empty]', 300)}")
        return "\n".join(lines)[:3800]

    async def _assign_conversation(
        self, session, actor, conversation_prefix: str, staff_prefix: str
    ) -> str:
        if not re.fullmatch(r"[0-9a-fA-F-]{8,36}", conversation_prefix):
            raise ValueError("Conversation ID must be at least 8 hexadecimal characters.")
        matches = (
            await session.scalars(
                select(Conversation).where(
                    Conversation.id.like(f"{conversation_prefix}%")
                )
            )
        ).all()
        if not matches:
            raise LookupError("Conversation was not found.")
        if len(matches) > 1:
            raise ValueError("Conversation ID prefix is ambiguous; use more characters.")
        conversation = matches[0]
        visible_staff_ids = await self._visible_staff_ids(session, actor)
        if (
            visible_staff_ids is not None
            and conversation.assigned_to_staff_id is not None
            and conversation.assigned_to_staff_id not in visible_staff_ids
        ):
            raise LookupError("Conversation was not found in your team's workload.")
        if not re.fullmatch(r"[0-9a-fA-F-]{8,36}", staff_prefix):
            raise ValueError("Staff ID must be at least 8 hexadecimal characters.")
        targets = (
            await session.scalars(
                select(StaffMember).where(StaffMember.id.like(f"{staff_prefix}%"))
            )
        ).all()
        if not targets:
            raise LookupError("Staff member was not found.")
        if len(targets) > 1:
            raise ValueError("Staff ID prefix is ambiguous; use more characters.")
        target = targets[0]
        if not target.is_active:
            raise ValueError("Choose an active staff member.")
        if visible_staff_ids is not None and target.id not in visible_staff_ids:
            raise StaffAuthorizationError(
                "You can assign conversations only to members of your own team."
            )
        previous_staff_id = conversation.assigned_to_staff_id
        if previous_staff_id == target.id:
            return "That conversation is already assigned to this staff member."
        conversation.assigned_to_staff_id = target.id
        session.add(
            ConversationAssignmentEvent(
                id=str(uuid4()),
                conversation_id=conversation.id,
                from_staff_id=previous_staff_id,
                to_staff_id=target.id,
                changed_by_staff_id=actor.id,
                reason="staff_portal_assignment",
            )
        )
        session.add(
            AuditEvent(
                id=str(uuid4()),
                actor_type="staff",
                actor_staff_id=actor.id,
                action="conversation.assigned",
                entity_type="conversation",
                entity_id=conversation.id,
                before_state={"assigned_to_staff_id": previous_staff_id},
                after_state={"assigned_to_staff_id": target.id},
            )
        )
        await session.commit()
        return f"Conversation {conversation.id[:8]} assigned to {target.display_name}."

    async def _inbox(self, session, role: str) -> str:
        actions = ApprovalService.ROLE_ACTIONS.get(role, set())
        if not actions:
            return "Your staff role has no approval permissions."
        requests = (
            await session.scalars(
                select(ApprovalRequest)
                .where(
                    ApprovalRequest.status == "pending",
                    ApprovalRequest.action_type.in_(sorted(actions)),
                )
                .order_by(ApprovalRequest.created_at.asc())
                .limit(10)
            )
        ).all()
        if not requests:
            return "Your approval inbox is clear. No pending requests."

        lines = ["Pending approvals (oldest first):"]
        for request in requests:
            detail = request.action_type
            if request.reply_draft_id:
                draft = await session.get(ReplyDraft, request.reply_draft_id)
                if draft is not None:
                    detail += f" — {self._preview(draft.body)}"
            elif request.action_type.startswith("lead."):
                name = request.payload.get("contact_name") or "Unknown contact"
                service = request.payload.get("service_interest") or "Service not specified"
                detail += f" — {name}: {self._preview(service)}"
            elif request.action_type == "follow_up.create":
                due = request.payload.get("due_at", "No due date")
                detail += f" — {self._preview(request.payload.get('description', ''))} ({due})"
            elif request.action_type.startswith("opportunity."):
                detail += f" — {self._preview(request.payload.get('title', 'Opportunity'))}"
            created = request.created_at
            if created.tzinfo is None:
                created = created.replace(tzinfo=UTC)
            lines.extend(
                [
                    "",
                    f"{request.id[:8]} · {detail}",
                    f"Created {created.strftime('%d %b %H:%M UTC')}",
                ]
            )
        lines.extend(["", "Use /approve <id> or /reject <id> <reason>."])
        return "\n".join(lines)[:3800]

    async def _find_request(self, session, request_prefix: str) -> ApprovalRequest:
        if not re.fullmatch(r"[0-9a-fA-F-]{8,36}", request_prefix):
            raise ValueError("Request ID must be at least 8 hexadecimal characters.")
        matches = (
            await session.scalars(
                select(ApprovalRequest).where(
                    ApprovalRequest.id.like(f"{request_prefix}%")
                )
            )
        ).all()
        if not matches:
            raise LookupError("Approval request was not found.")
        if len(matches) > 1:
            raise ValueError("Request ID prefix is ambiguous; use more characters.")
        return matches[0]

    @staticmethod
    def _require_sales(role: str) -> None:
        if role not in {"admin", "sales_manager", "sales"}:
            raise StaffAuthorizationError(
                "Only admin or sales staff and sales managers can access CRM operations."
            )

    async def _visible_staff_ids(self, session, staff) -> list[str] | None:
        if staff.role == "admin":
            return None
        if staff.role.endswith("_manager"):
            team_ids = select(StaffTeamMembership.team_id).where(
                StaffTeamMembership.staff_id == staff.id
            )
            member_ids = (
                await session.scalars(
                    select(StaffTeamMembership.staff_id).where(
                        StaffTeamMembership.team_id.in_(team_ids)
                    )
                )
            ).all()
            return list(set(member_ids) | {staff.id})
        return [staff.id]

    async def _leads(self, session, staff, status_filter: str | None) -> str:
        allowed = {"new", "contacted", "qualified", "disqualified", "converted"}
        query = select(Lead).order_by(Lead.updated_at.desc()).limit(10)
        visible_staff_ids = await self._visible_staff_ids(session, staff)
        if visible_staff_ids is not None:
            query = query.where(
                or_(
                    Lead.assigned_to_staff_id.in_(visible_staff_ids),
                    (Lead.assigned_to_staff_id.is_(None) & (Lead.intent == "buying")),
                )
            )
        if status_filter:
            if status_filter not in allowed:
                return "Invalid lead status. Use: " + ", ".join(sorted(allowed))
            query = query.where(Lead.status == status_filter)
        leads = (await session.scalars(query)).all()
        if not leads:
            return "No leads found."
        lines = ["Latest leads:"]
        for lead in leads:
            name = lead.contact_name or lead.business_name or "Unnamed lead"
            service = lead.service_interest or "Service not specified"
            lines.append(
                f"{lead.id[:8]} · {self._preview(name, 45)} — "
                f"{self._preview(service, 55)} [{lead.status}]"
            )
        lines.append("Use /lead <id> for details.")
        return "\n".join(lines)[:3800]

    async def _assign_lead(self, session, actor, lead_prefix: str, staff_prefix: str) -> str:
        lead = await self._find_lead(session, lead_prefix, actor)
        if not re.fullmatch(r"[0-9a-fA-F-]{8,36}", staff_prefix):
            raise ValueError("Staff ID must be at least 8 hexadecimal characters.")
        staff_matches = (
            await session.scalars(
                select(StaffMember).where(StaffMember.id.like(f"{staff_prefix}%"))
            )
        ).all()
        if not staff_matches:
            raise LookupError("Staff member was not found.")
        if len(staff_matches) > 1:
            raise ValueError("Staff ID prefix is ambiguous; use more characters.")
        target = staff_matches[0]
        if not target.is_active or target.role not in {"admin", "sales_manager", "sales"}:
            raise ValueError("Choose an active sales team member.")
        visible_staff_ids = await self._visible_staff_ids(session, actor)
        if visible_staff_ids is not None and target.id not in visible_staff_ids:
            raise StaffAuthorizationError(
                "You can assign leads only to members of your own team."
            )
        previous_staff_id = lead.assigned_to_staff_id
        lead.assigned_to_staff_id = target.id
        session.add(
            AuditEvent(
                id=str(uuid4()),
                actor_type="staff",
                actor_staff_id=actor.id,
                action="lead.assigned",
                entity_type="lead",
                entity_id=lead.id,
                before_state={"assigned_to_staff_id": previous_staff_id},
                after_state={"assigned_to_staff_id": target.id},
            )
        )
        await session.commit()
        return f"Lead {lead.id[:8]} assigned to {target.display_name}."

    async def _lead_detail(self, session, staff, prefix: str) -> str:
        lead = await self._find_lead(session, prefix, staff)
        opportunities = (
            await session.scalars(
                select(Opportunity).where(Opportunity.lead_id == lead.id)
            )
        ).all()
        followups = (
            await session.scalars(
                select(FollowUp)
                .where(FollowUp.lead_id == lead.id, FollowUp.status == "pending")
                .order_by(FollowUp.due_at.asc())
                .limit(5)
            )
        ).all()
        lines = [
            f"Lead {lead.id[:8]} — {lead.status}",
            f"Contact: {lead.contact_name or 'Not provided'}",
            f"Business: {lead.business_name or 'Not provided'}",
            f"Phone: {lead.contact_phone or 'Not provided'}",
            f"Email: {lead.contact_email or 'Not provided'}",
            f"Service: {lead.service_interest or 'Not provided'}",
            f"Budget: {lead.budget_range or 'Not provided'}",
            f"Timeline: {lead.timeline or 'Not provided'}",
            f"Source: {lead.source_channel}",
            f"Summary: {self._preview(lead.summary, 500)}",
            f"Opportunities: {len(opportunities)}",
            f"Pending follow-ups: {len(followups)}",
        ]
        for item in followups:
            due = item.due_at.replace(tzinfo=UTC) if item.due_at.tzinfo is None else item.due_at
            lines.append(
                f"- {due.strftime('%d %b %Y %H:%M UTC')}: "
                f"{self._preview(item.description)}"
            )
        return "\n".join(lines)[:3800]

    async def _pipeline(self, session, staff) -> str:
        visible_staff_ids = await self._visible_staff_ids(session, staff)
        lead_query = select(Lead.id)
        if visible_staff_ids is not None:
            lead_query = lead_query.where(
                or_(
                    Lead.assigned_to_staff_id.in_(visible_staff_ids),
                    (Lead.assigned_to_staff_id.is_(None) & (Lead.intent == "buying")),
                )
            )
        lead_rows = (
            await session.execute(
                select(Lead.status, func.count(Lead.id))
                .where(Lead.id.in_(lead_query))
                .group_by(Lead.status)
            )
        ).all()
        opportunity_query = (
            select(Opportunity.stage, func.count(Opportunity.id))
            .join(Lead, Lead.id == Opportunity.lead_id)
            .where(Lead.id.in_(lead_query))
            .group_by(Opportunity.stage)
        )
        opportunity_rows = (await session.execute(opportunity_query)).all()
        lead_total = sum(count for _, count in lead_rows)
        opportunity_total = sum(count for _, count in opportunity_rows)
        lines = [
            "Agency pipeline",
            f"Leads: {lead_total}",
            *[f"- {status}: {count}" for status, count in lead_rows],
            f"Opportunities: {opportunity_total}",
            *[f"- {stage}: {count}" for stage, count in opportunity_rows],
        ]
        return "\n".join(lines)

    async def _followups(self, session, staff) -> str:
        query = (
            select(FollowUp, Lead)
            .join(Lead, Lead.id == FollowUp.lead_id)
            .where(FollowUp.status == "pending")
            .order_by(FollowUp.due_at.asc())
            .limit(10)
        )
        visible_staff_ids = await self._visible_staff_ids(session, staff)
        if visible_staff_ids is not None:
            query = query.where(
                or_(
                    FollowUp.assigned_to_staff_id.in_(visible_staff_ids),
                    Lead.assigned_to_staff_id.in_(visible_staff_ids),
                    (Lead.assigned_to_staff_id.is_(None) & (Lead.intent == "buying")),
                )
            )
        rows = (await session.execute(query)).all()
        if not rows:
            return "No pending follow-ups."
        lines = ["Upcoming follow-ups:"]
        for follow_up, lead in rows:
            due = follow_up.due_at
            if due.tzinfo is None:
                due = due.replace(tzinfo=UTC)
            name = lead.contact_name or lead.business_name or lead.id[:8]
            lines.append(
                f"{follow_up.id[:8]} · {name} · "
                f"{due.strftime('%d %b %Y %H:%M UTC')} — "
                f"{self._preview(follow_up.description)}"
            )
        return "\n".join(lines)[:3800]

    async def _knowledge(self, session, role: str) -> str:
        query = select(AgencyKnowledge).where(
            AgencyKnowledge.verification_status == "verified"
        )
        if role == "admin":
            query = select(AgencyKnowledge).where(
                AgencyKnowledge.verification_status.in_(["verified", "draft"])
            )
        records = (
            await session.scalars(
                query.order_by(AgencyKnowledge.updated_at.desc()).limit(15)
            )
        ).all()
        if not records:
            return "No agency knowledge records are available."
        lines = ["Agency knowledge:"]
        for item in records:
            lines.append(
                f"{item.id[:8]} · [{item.verification_status}] {item.category}: "
                f"{self._preview(item.question, 90)}"
            )
        if role == "admin":
            lines.append("Use /verify-knowledge <id> or /archive-knowledge <id>.")
        return "\n".join(lines)[:3800]

    async def _propose_knowledge(self, session, staff, command_text: str) -> str:
        fields = [part.strip() for part in command_text.partition(" ")[2].split("|")]
        if len(fields) != 4 or not all(fields):
            return (
                "Usage: /propose-knowledge <category> | <question> | "
                "<answer> | <source reference>"
            )
        category, question, answer, source = fields
        if len(category) > 120 or len(question) > 2000 or len(answer) > 5000:
            raise ValueError("Knowledge fields exceed their allowed length.")
        record = AgencyKnowledge(
            id=str(uuid4()),
            category=category,
            question=question,
            answer=answer,
            source_reference=source[:500],
            verification_status="draft",
        )
        session.add(record)
        await session.flush()
        session.add(
            AuditEvent(
                id=str(uuid4()),
                actor_type="staff",
                actor_staff_id=staff.id,
                action="agency_knowledge.proposed",
                entity_type="agency_knowledge",
                entity_id=record.id,
                after_state={"verification_status": "draft", "category": category},
                metadata_json={"source_reference": record.source_reference},
            )
        )
        await session.commit()
        return (
            f"Knowledge draft {record.id[:8]} saved. An admin must verify its source "
            "before Gemini can use it."
        )

    async def _verify_knowledge(self, session, staff, prefix: str) -> str:
        record = await self._find_knowledge(session, prefix)
        if record.verification_status != "draft":
            raise ValueError("Only draft knowledge can be verified.")
        now = datetime.now(UTC)
        record.verification_status = "verified"
        record.verified_by_staff_id = staff.id
        record.verified_at = now
        record.updated_at = now
        session.add(
            AuditEvent(
                id=str(uuid4()),
                actor_type="staff",
                actor_staff_id=staff.id,
                action="agency_knowledge.verified",
                entity_type="agency_knowledge",
                entity_id=record.id,
                before_state={"verification_status": "draft"},
                after_state={"verification_status": "verified"},
                metadata_json={"source_reference": record.source_reference},
            )
        )
        await session.commit()
        return f"Knowledge {record.id[:8]} verified and available to the agent."

    async def _archive_knowledge(self, session, staff, prefix: str) -> str:
        record = await self._find_knowledge(session, prefix)
        if record.verification_status == "archived":
            raise ValueError("Knowledge is already archived.")
        previous = record.verification_status
        record.verification_status = "archived"
        record.updated_at = datetime.now(UTC)
        session.add(
            AuditEvent(
                id=str(uuid4()),
                actor_type="staff",
                actor_staff_id=staff.id,
                action="agency_knowledge.archived",
                entity_type="agency_knowledge",
                entity_id=record.id,
                before_state={"verification_status": previous},
                after_state={"verification_status": "archived"},
            )
        )
        await session.commit()
        return f"Knowledge {record.id[:8]} archived and removed from agent context."

    async def _find_knowledge(self, session, prefix: str) -> AgencyKnowledge:
        if not re.fullmatch(r"[0-9a-fA-F-]{8,36}", prefix):
            raise ValueError("Knowledge ID must be at least 8 hexadecimal characters.")
        matches = (
            await session.scalars(
                select(AgencyKnowledge).where(AgencyKnowledge.id.like(f"{prefix}%"))
            )
        ).all()
        if not matches:
            raise LookupError("Agency knowledge record was not found.")
        if len(matches) > 1:
            raise ValueError("Knowledge ID prefix is ambiguous; use more characters.")
        return matches[0]

    async def _propose_followup(self, session, staff, command_text: str) -> str:
        left, separator, description = command_text.partition("|")
        parts = left.strip().split()
        if not separator or len(parts) != 3 or not description.strip():
            return (
                "Usage: /propose-followup <lead-id> <ISO-8601-with-timezone> | "
                "<description>"
            )
        lead = await self._find_lead(session, parts[1], staff)
        try:
            due_at = datetime.fromisoformat(parts[2])
        except ValueError as exc:
            raise ValueError("Due date must be ISO-8601, including a timezone.") from exc
        if due_at.tzinfo is None:
            raise ValueError("Due date must include a timezone, for example +03:00.")
        due_at = due_at.astimezone(UTC)
        if due_at <= datetime.now(UTC):
            raise ValueError("Follow-up due date must be in the future.")
        payload = {
            "lead_id": lead.id,
            "description": description.strip()[:1000],
            "due_at": due_at.isoformat(),
            "assigned_to_staff_id": staff.id,
        }
        payload_hash = ApprovalService._hash_payload(payload)
        request_id = str(uuid4())
        request = ApprovalRequest(
            id=request_id,
            action_type="follow_up.create",
            status="pending",
            target_type="follow_up",
            target_id=None,
            idempotency_key=f"follow_up.create:{request_id}",
            payload=payload,
            payload_hash=payload_hash,
            requested_by_staff_id=staff.id,
        )
        session.add(request)
        session.add(
            AuditEvent(
                id=str(uuid4()),
                actor_type="staff",
                actor_staff_id=staff.id,
                action="follow_up.approval_requested",
                entity_type="lead",
                entity_id=lead.id,
                approval_request_id=request_id,
                after_state={"status": "pending", "due_at": due_at.isoformat()},
                metadata_json={"description": payload["description"]},
            )
        )
        await session.commit()
        return (
            f"Follow-up proposal {request_id[:8]} submitted for staff approval. "
            "Use /inbox to review it."
        )

    async def _propose_opportunity(self, session, staff, command_text: str) -> str:
        fields = [part.strip() for part in command_text.partition(" ")[2].split("|")]
        if len(fields) != 3 or not all(fields):
            return (
                "Usage: /propose-opportunity <lead-id> | <title> | "
                "<amount> [KES]"
            )
        lead = await self._find_lead(session, fields[0], staff)
        title = fields[1][:255]
        amount_parts = fields[2].split()
        if len(amount_parts) not in {1, 2}:
            raise ValueError("Amount must be a number optionally followed by a currency code.")
        try:
            amount = Decimal(amount_parts[0])
        except InvalidOperation as exc:
            raise ValueError("Opportunity amount must be a valid number.") from exc
        if not amount.is_finite() or amount < 0 or amount > Decimal("9999999999.99"):
            raise ValueError("Opportunity amount is outside the allowed range.")
        currency = amount_parts[1].upper() if len(amount_parts) == 2 else "KES"
        if not re.fullmatch(r"[A-Z]{3}", currency):
            raise ValueError("Currency must be a three-letter ISO code.")
        payload = {
            "lead_id": lead.id,
            "title": title,
            "service_name": lead.service_interest,
            "amount": str(amount),
            "currency": currency,
            "stage": "discovery",
        }
        request_id = str(uuid4())
        request = ApprovalRequest(
            id=request_id,
            action_type="opportunity.create",
            status="pending",
            target_type="opportunity",
            idempotency_key=f"opportunity.create:{request_id}",
            payload=payload,
            payload_hash=ApprovalService._hash_payload(payload),
            requested_by_staff_id=staff.id,
        )
        session.add(request)
        session.add(
            AuditEvent(
                id=str(uuid4()),
                actor_type="staff",
                actor_staff_id=staff.id,
                action="opportunity.approval_requested",
                entity_type="lead",
                entity_id=lead.id,
                approval_request_id=request_id,
                after_state={"status": "pending", "title": title},
                metadata_json={"amount": str(amount), "currency": currency},
            )
        )
        await session.commit()
        return (
            f"Opportunity proposal {request_id[:8]} submitted for staff approval. "
            "Use /inbox to review it."
        )

    async def _find_lead(self, session, prefix: str, staff) -> Lead:
        if not re.fullmatch(r"[0-9a-fA-F-]{8,36}", prefix):
            raise ValueError("Lead ID must be at least 8 hexadecimal characters.")
        matches = (
            await session.scalars(select(Lead).where(Lead.id.like(f"{prefix}%")))
        ).all()
        if not matches:
            raise LookupError("Lead was not found.")
        if len(matches) > 1:
            raise ValueError("Lead ID prefix is ambiguous; use more characters.")
        lead = matches[0]
        visible_staff_ids = await self._visible_staff_ids(session, staff)
        if (
            visible_staff_ids is not None
            and lead.assigned_to_staff_id not in visible_staff_ids
            and not (lead.assigned_to_staff_id is None and lead.intent == "buying")
        ):
            raise LookupError("Lead was not found in your assigned workload.")
        return lead

    @staticmethod
    def _preview(value: str, limit: int = 110) -> str:
        normalized = " ".join(value.split())
        return normalized if len(normalized) <= limit else normalized[: limit - 1] + "…"

    @staticmethod
    def _help_text() -> str:
        return (
            "CX-BOT staff commands\n"
            "/dashboard — view your assigned workload\n"
            "/customers — list assigned customer conversations\n"
            "/conversation <id> — inspect recent messages for an assigned conversation\n"
            "/assign-conversation <conversation-id> <staff-id> — assign within your team\n"
            "/inbox — list approvals assigned to your role\n"
            "/approve <id> — approve a CRM action or customer reply\n"
            "/reject <id> <reason> — reject with an audit reason\n"
            "/leads [status] — list leads (admin/sales)\n"
            "/assign-lead <lead-id> <staff-id> — assign a lead (admin/sales manager)\n"
            "/lead <id> — inspect a lead (admin/sales)\n"
            "/pipeline — view pipeline totals (admin/sales)\n"
            "/followups — list pending follow-ups (admin/sales)\n"
            "/propose-followup <lead-id> <ISO-8601> | <description> — request a follow-up\n"
            "/propose-opportunity <lead-id> | <title> | <amount> [KES]\n"
            "/knowledge — list verified knowledge (admin also sees drafts)\n"
            "/propose-knowledge <category> | <question> | <answer> | <source>\n"
            "/verify-knowledge <id> — admin verifies a source\n"
            "/archive-knowledge <id> — admin archives a fact\n"
            "/help — show these commands"
        )

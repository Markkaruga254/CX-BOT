import re
from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import func, select

from app.db.database import Database
from app.db.models import (
    ApprovalRequest,
    AuditEvent,
    FollowUp,
    Lead,
    Opportunity,
    ReplyDraft,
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
                if command == "/inbox":
                    return await self._inbox(session, staff.role)
                if command == "/leads":
                    self._require_sales(staff.role)
                    return await self._leads(session, parts[1] if len(parts) > 1 else None)
                if command == "/lead":
                    self._require_sales(staff.role)
                    if len(parts) != 2:
                        return "Usage: /lead <lead-id>"
                    return await self._lead_detail(session, parts[1])
                if command == "/pipeline":
                    self._require_sales(staff.role)
                    return await self._pipeline(session)
                if command == "/followups":
                    self._require_sales(staff.role)
                    return await self._followups(session)
                if command == "/propose-followup":
                    self._require_sales(staff.role)
                    return await self._propose_followup(session, staff, message.text)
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
        if role not in {"admin", "sales"}:
            raise StaffAuthorizationError("Only admin or sales staff can access CRM operations.")

    async def _leads(self, session, status_filter: str | None) -> str:
        allowed = {"new", "contacted", "qualified", "disqualified", "converted"}
        query = select(Lead).order_by(Lead.updated_at.desc()).limit(10)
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

    async def _lead_detail(self, session, prefix: str) -> str:
        lead = await self._find_lead(session, prefix)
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

    async def _pipeline(self, session) -> str:
        lead_rows = (
            await session.execute(
                select(Lead.status, func.count(Lead.id)).group_by(Lead.status)
            )
        ).all()
        opportunity_rows = (
            await session.execute(
                select(Opportunity.stage, func.count(Opportunity.id)).group_by(
                    Opportunity.stage
                )
            )
        ).all()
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

    async def _followups(self, session) -> str:
        rows = (
            await session.execute(
                select(FollowUp, Lead)
                .join(Lead, Lead.id == FollowUp.lead_id)
                .where(FollowUp.status == "pending")
                .order_by(FollowUp.due_at.asc())
                .limit(10)
            )
        ).all()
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

    async def _propose_followup(self, session, staff, command_text: str) -> str:
        left, separator, description = command_text.partition("|")
        parts = left.strip().split()
        if not separator or len(parts) != 3 or not description.strip():
            return (
                "Usage: /propose-followup <lead-id> <ISO-8601-with-timezone> | "
                "<description>"
            )
        lead = await self._find_lead(session, parts[1])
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

    async def _find_lead(self, session, prefix: str) -> Lead:
        if not re.fullmatch(r"[0-9a-fA-F-]{8,36}", prefix):
            raise ValueError("Lead ID must be at least 8 hexadecimal characters.")
        matches = (
            await session.scalars(select(Lead).where(Lead.id.like(f"{prefix}%")))
        ).all()
        if not matches:
            raise LookupError("Lead was not found.")
        if len(matches) > 1:
            raise ValueError("Lead ID prefix is ambiguous; use more characters.")
        return matches[0]

    @staticmethod
    def _preview(value: str, limit: int = 110) -> str:
        normalized = " ".join(value.split())
        return normalized if len(normalized) <= limit else normalized[: limit - 1] + "…"

    @staticmethod
    def _help_text() -> str:
        return (
            "CX-BOT staff commands\n"
            "/inbox — list approvals assigned to your role\n"
            "/approve <id> — approve a CRM action or customer reply\n"
            "/reject <id> <reason> — reject with an audit reason\n"
            "/leads [status] — list leads (admin/sales)\n"
            "/lead <id> — inspect a lead (admin/sales)\n"
            "/pipeline — view pipeline totals (admin/sales)\n"
            "/followups — list pending follow-ups (admin/sales)\n"
            "/propose-followup <lead-id> <ISO-8601> | <description> — request a follow-up\n"
            "/help — show these commands"
        )

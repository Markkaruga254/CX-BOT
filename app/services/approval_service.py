import hashlib
import json
from datetime import UTC, datetime
from decimal import Decimal
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import (
    ApprovalRequest,
    AuditEvent,
    Conversation,
    FollowUp,
    Lead,
    Opportunity,
    OutboundMessage,
    ReplyDraft,
    StaffMember,
    StaffSession,
)


class ApprovalError(RuntimeError):
    """An approval cannot be completed in the current state."""


class StaffAuthorizationError(PermissionError):
    """The Telegram sender is not authorized for the requested action."""


class ApprovalService:
    """Server-side staff authorization and atomic approval execution."""

    ROLE_ACTIONS = {
        "admin": {
            "lead.create",
            "lead.update",
            "opportunity.create",
            "opportunity.update",
            "follow_up.create",
            "reply.send",
        },
        "sales_manager": {
            "lead.create",
            "lead.update",
            "opportunity.create",
            "opportunity.update",
            "follow_up.create",
            "reply.send",
        },
        "sales": {
            "lead.create",
            "lead.update",
            "opportunity.create",
            "opportunity.update",
            "follow_up.create",
            "reply.send",
        },
        "marketing_manager": {"reply.send"},
        "marketing": {"reply.send"},
        "support_manager": {"reply.send"},
        "support": {"reply.send"},
    }

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def review(
        self,
        *,
        request_id: str,
        telegram_user_id: int,
        approve: bool,
        rejection_reason: str | None = None,
    ) -> ApprovalRequest:
        staff = await self._session.scalar(
            select(StaffMember).where(
                StaffMember.telegram_user_id == telegram_user_id,
                StaffMember.is_active.is_(True),
            )
        )
        if staff is None:
            raise StaffAuthorizationError("Telegram account is not provisioned as active staff")
        if staff.email is not None:
            active_session = await self._session.scalar(
                select(StaffSession.id).where(
                    StaffSession.staff_id == staff.id,
                    StaffSession.revoked_at.is_(None),
                    StaffSession.expires_at > datetime.now(UTC),
                ).limit(1)
            )
            if not staff.auth_user_id or active_session is None:
                raise StaffAuthorizationError(
                    "A valid email-authenticated staff session is required"
                )

        request = await self._session.scalar(
            select(ApprovalRequest)
            .where(ApprovalRequest.id == request_id)
            .with_for_update()
        )
        if request is None:
            raise ApprovalError("Approval request was not found")
        if request.action_type not in self.ROLE_ACTIONS.get(staff.role, set()):
            raise StaffAuthorizationError(
                f"Role '{staff.role}' cannot approve action '{request.action_type}'"
            )
        if request.status != "pending":
            raise ApprovalError(f"Approval request is already {request.status}")

        snapshot_timestamp = request.payload.get("conversation_updated_at")
        if snapshot_timestamp and request.conversation_id:
            conversation = await self._session.get(Conversation, request.conversation_id)
            if (
                conversation is None
                or self._timestamp(conversation.updated_at) != snapshot_timestamp
            ):
                request.status = "stale"
                request.updated_at = datetime.now(UTC)
                if request.reply_draft_id:
                    draft = await self._session.get(ReplyDraft, request.reply_draft_id)
                    if draft is not None:
                        draft.status = "stale"
                        draft.updated_at = datetime.now(UTC)
                await self._session.commit()
                raise ApprovalError("Conversation changed; this proposal must be reviewed again")

        expected_hash = self._hash_payload(request.payload)
        if expected_hash != request.payload_hash:
            request.status = "stale"
            request.updated_at = datetime.now(UTC)
            await self._session.commit()
            raise ApprovalError("Approval payload changed; a fresh review is required")

        if not approve and (not rejection_reason or not rejection_reason.strip()):
            raise ValueError("A reason is required when rejecting an approval request")

        now = datetime.now(UTC)
        request.reviewed_by_staff_id = staff.id
        request.reviewed_at = now
        request.updated_at = now

        if not approve:
            request.status = "rejected"
            request.rejection_reason = rejection_reason.strip()[:1000]
            if request.reply_draft_id:
                draft = await self._session.get(ReplyDraft, request.reply_draft_id)
                if draft is not None:
                    draft.status = "rejected"
                    draft.reviewed_by_staff_id = staff.id
                    draft.reviewed_at = now
                    draft.updated_at = now
            self._audit(
                staff=staff,
                request=request,
                action="approval.rejected",
                entity_type=request.target_type,
                entity_id=request.target_id,
                after_state={"status": "rejected", "reason": request.rejection_reason},
            )
            await self._session.commit()
            return request

        if request.action_type == "lead.create":
            await self._approve_lead_create(request, staff)
        elif request.action_type == "lead.update":
            await self._approve_lead_update(request, staff)
        elif request.action_type == "opportunity.create":
            await self._approve_opportunity_create(request, staff)
        elif request.action_type == "opportunity.update":
            await self._approve_opportunity_update(request, staff)
        elif request.action_type == "follow_up.create":
            await self._approve_follow_up_create(request, staff)
        elif request.action_type == "reply.send":
            await self._approve_reply_draft(request, staff, now)
        else:
            raise ApprovalError(f"Unsupported approval action: {request.action_type}")

        self._audit(
            staff=staff,
            request=request,
            action="approval.approved",
            entity_type=request.target_type,
            entity_id=request.target_id,
            after_state={
                "approval_status": request.status,
                "action_type": request.action_type,
            },
        )
        await self._session.commit()
        return request

    async def _approve_lead_create(
        self, request: ApprovalRequest, staff: StaffMember
    ) -> None:
        payload = request.payload
        conversation_id = payload["conversation_id"]
        lead_values = {
            "id": str(uuid4()),
            "conversation_id": conversation_id,
            "contact_name": payload.get("contact_name"),
            "business_name": payload.get("business_name"),
            "contact_phone": payload.get("contact_phone"),
            "contact_email": payload.get("contact_email"),
            "service_interest": payload.get("service_interest"),
            "budget_range": payload.get("budget_range"),
            "timeline": payload.get("timeline"),
            "location": payload.get("location"),
            "intent": payload.get("intent") or "other",
            "summary": payload.get("summary") or "",
            "qualification_confidence": float(payload.get("confidence") or 0),
            "status": "qualified",
            "source_channel": payload.get("source_channel") or "telegram",
        }
        dialect = self._session.bind.dialect.name if self._session.bind else ""
        if dialect == "postgresql":
            statement = pg_insert(Lead).values(**lead_values).on_conflict_do_nothing(
                index_elements=["conversation_id"]
            )
            result = await self._session.execute(statement)
            created = result.rowcount == 1
        elif dialect == "sqlite":
            statement = sqlite_insert(Lead).values(**lead_values).on_conflict_do_nothing(
                index_elements=["conversation_id"]
            )
            result = await self._session.execute(statement)
            created = result.rowcount == 1
        else:
            existing = await self._session.scalar(
                select(Lead).where(Lead.conversation_id == conversation_id)
            )
            created = existing is None
            if created:
                self._session.add(Lead(**lead_values))
                await self._session.flush()

        lead = await self._session.scalar(
            select(Lead).where(Lead.conversation_id == conversation_id)
        )
        if lead is None:
            raise ApprovalError("Lead creation did not produce a durable lead record")
        request.target_id = lead.id
        request.status = "executed"
        request.executed_at = datetime.now(UTC)
        request.execution_result = {"lead_id": lead.id, "idempotent": not created}
        if created:
            self._audit(
                staff=staff,
                request=request,
                action="lead.created",
                entity_type="lead",
                entity_id=lead.id,
                after_state={"status": lead.status, "conversation_id": conversation_id},
            )

    async def _approve_lead_update(
        self, request: ApprovalRequest, staff: StaffMember
    ) -> None:
        lead = await self._session.get(Lead, request.target_id)
        if lead is None:
            raise ApprovalError("Lead no longer exists")
        allowed = {
            "contact_name",
            "business_name",
            "contact_phone",
            "contact_email",
            "service_interest",
            "budget_range",
            "timeline",
            "location",
            "intent",
            "summary",
            "confidence",
        }
        before = {
            key: getattr(lead, "qualification_confidence" if key == "confidence" else key)
            for key in request.payload
            if key in allowed
        }
        for key, value in request.payload.items():
            if key in allowed:
                setattr(
                    lead,
                    "qualification_confidence" if key == "confidence" else key,
                    float(value or 0) if key == "confidence" else value,
                )
        lead.updated_at = datetime.now(UTC)
        request.status = "executed"
        request.executed_at = datetime.now(UTC)
        request.execution_result = {"lead_id": lead.id}
        self._audit(
            staff=staff,
            request=request,
            action="lead.updated",
            entity_type="lead",
            entity_id=lead.id,
            before_state=before,
            after_state=request.payload,
        )

    async def _approve_opportunity_create(
        self, request: ApprovalRequest, staff: StaffMember
    ) -> None:
        payload = request.payload
        lead = await self._session.get(Lead, payload["lead_id"])
        if lead is None:
            raise ApprovalError("Opportunity cannot be created without an existing lead")
        opportunity = Opportunity(
            id=str(uuid4()),
            lead_id=lead.id,
            title=payload["title"],
            service_name=payload.get("service_name"),
            amount=Decimal(str(payload["amount"])) if payload.get("amount") is not None else None,
            currency=payload.get("currency") or "KES",
            stage=payload.get("stage") or "discovery",
            expected_close_at=self._parse_datetime(payload.get("expected_close_at")),
            owner_staff_id=payload.get("owner_staff_id"),
        )
        self._session.add(opportunity)
        await self._session.flush()
        request.target_id = opportunity.id
        request.status = "executed"
        request.executed_at = datetime.now(UTC)
        request.execution_result = {"opportunity_id": opportunity.id}
        self._audit(
            staff=staff,
            request=request,
            action="opportunity.created",
            entity_type="opportunity",
            entity_id=opportunity.id,
            after_state={"lead_id": lead.id, "stage": opportunity.stage},
        )

    async def _approve_opportunity_update(
        self, request: ApprovalRequest, staff: StaffMember
    ) -> None:
        opportunity = await self._session.get(Opportunity, request.target_id)
        if opportunity is None:
            raise ApprovalError("Opportunity no longer exists")
        allowed = {
            "title",
            "service_name",
            "amount",
            "currency",
            "stage",
            "expected_close_at",
            "owner_staff_id",
        }
        before = {}
        for key, value in request.payload.items():
            if key not in allowed:
                continue
            before[key] = getattr(opportunity, key)
            if key == "amount":
                value = Decimal(str(value)) if value is not None else None
            elif key == "expected_close_at":
                value = self._parse_datetime(value)
            setattr(opportunity, key, value)
        opportunity.updated_at = datetime.now(UTC)
        request.status = "executed"
        request.executed_at = datetime.now(UTC)
        request.execution_result = {"opportunity_id": opportunity.id}
        self._audit(
            staff=staff,
            request=request,
            action="opportunity.updated",
            entity_type="opportunity",
            entity_id=opportunity.id,
            before_state=before,
            after_state=request.payload,
        )

    async def _approve_follow_up_create(
        self, request: ApprovalRequest, staff: StaffMember
    ) -> None:
        payload = request.payload
        lead = await self._session.get(Lead, payload["lead_id"])
        if lead is None:
            raise ApprovalError("Follow-up cannot be scheduled without an existing lead")
        due_at = self._parse_datetime(payload.get("due_at"))
        if due_at is None:
            raise ApprovalError("A follow-up due date is required")
        if due_at <= datetime.now(UTC):
            raise ApprovalError("Follow-up due date must be in the future")
        opportunity_id = payload.get("opportunity_id")
        if opportunity_id is not None:
            opportunity = await self._session.get(Opportunity, opportunity_id)
            if opportunity is None or opportunity.lead_id != lead.id:
                raise ApprovalError("Follow-up opportunity must belong to the selected lead")
        assigned_to = payload.get("assigned_to_staff_id")
        if assigned_to is not None:
            assignee = await self._session.get(StaffMember, assigned_to)
            if assignee is None or not assignee.is_active:
                raise ApprovalError("Follow-up assignee must be active staff")
        follow_up = FollowUp(
            id=str(uuid4()),
            lead_id=lead.id,
            opportunity_id=opportunity_id,
            assigned_to_staff_id=assigned_to,
            description=payload["description"],
            due_at=due_at,
            status="pending",
        )
        self._session.add(follow_up)
        await self._session.flush()
        request.target_id = follow_up.id
        request.status = "executed"
        request.executed_at = datetime.now(UTC)
        request.execution_result = {"follow_up_id": follow_up.id}
        self._audit(
            staff=staff,
            request=request,
            action="follow_up.created",
            entity_type="follow_up",
            entity_id=follow_up.id,
            after_state={"lead_id": lead.id, "due_at": follow_up.due_at.isoformat()},
        )

    async def _approve_reply_draft(
        self, request: ApprovalRequest, staff: StaffMember, now: datetime
    ) -> None:
        draft = await self._session.get(ReplyDraft, request.reply_draft_id)
        if draft is None or draft.status != "pending":
            raise ApprovalError("Reply draft is no longer pending review")
        if (
            draft.id != request.payload.get("draft_id")
            or draft.body != request.payload.get("body")
        ):
            draft.status = "stale"
            request.status = "stale"
            await self._session.commit()
            raise ApprovalError("Reply draft changed; a fresh review is required")
        outbox = await self._session.scalar(
            select(OutboundMessage).where(OutboundMessage.reply_draft_id == draft.id)
        )
        if outbox is None:
            outbox = OutboundMessage(
                id=str(uuid4()),
                conversation_id=draft.conversation_id,
                reply_draft_id=draft.id,
                approval_request_id=request.id,
                status="pending",
            )
            self._session.add(outbox)
            await self._session.flush()
        draft.status = "approved"
        draft.reviewed_by_staff_id = staff.id
        draft.reviewed_at = now
        draft.updated_at = now
        request.status = "approved"
        request.execution_result = {
            "draft_id": draft.id,
            "outbox_id": outbox.id,
            "ready_for_dispatch": True,
        }

    def _audit(
        self,
        *,
        staff: StaffMember,
        request: ApprovalRequest,
        action: str,
        entity_type: str,
        entity_id: str | None,
        after_state: dict | None = None,
        before_state: dict | None = None,
    ) -> None:
        self._session.add(
            AuditEvent(
                id=str(uuid4()),
                actor_type="staff",
                actor_staff_id=staff.id,
                action=action,
                entity_type=entity_type,
                entity_id=entity_id,
                approval_request_id=request.id,
                before_state=before_state,
                after_state=after_state,
                metadata_json={"telegram_user_id": staff.telegram_user_id},
            )
        )

    @staticmethod
    def _hash_payload(payload: dict) -> str:
        canonical = json.dumps(
            payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False
        ).encode("utf-8")
        return hashlib.sha256(canonical).hexdigest()

    @staticmethod
    def _timestamp(value: datetime) -> str:
        if value.tzinfo is None:
            value = value.replace(tzinfo=UTC)
        return value.isoformat()

    @staticmethod
    def _parse_datetime(value: str | datetime | None) -> datetime | None:
        if value is None:
            return None
        parsed = value if isinstance(value, datetime) else datetime.fromisoformat(value)
        if parsed.tzinfo is None:
            return parsed.replace(tzinfo=UTC)
        return parsed

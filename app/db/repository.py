import hashlib
import json
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from sqlalchemy import desc, or_, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import (
    ApprovalRequest,
    AuditEvent,
    Conversation,
    Lead,
    Message,
    OutboundMessage,
    ReplyDraft,
    StaffMember,
    TelegramUpdatePayload,
    TelegramUpdateProcessing,
    TelegramUpdateReceipt,
)
from app.integrations.telegram import TelegramUpdate


class ConversationRepository:
    """Durable Telegram inbox and conversation state."""

    PROCESSING_LEASE = timedelta(minutes=15)

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def _insert_once(self, model, values: dict, conflict_column: str) -> bool:
        dialect = self._session.bind.dialect.name if self._session.bind else ""
        if dialect == "postgresql":
            statement = pg_insert(model).values(**values).on_conflict_do_nothing(
                index_elements=[conflict_column]
            )
            result = await self._session.execute(statement)
            return result.rowcount == 1
        if dialect == "sqlite":
            statement = sqlite_insert(model).values(**values).on_conflict_do_nothing(
                index_elements=[conflict_column]
            )
            result = await self._session.execute(statement)
            return result.rowcount == 1
        existing = await self._session.get(model, values[conflict_column])
        if existing is not None:
            return False
        self._session.add(model(**values))
        await self._session.flush()
        return True

    async def record_telegram_update(self, update: TelegramUpdate) -> bool:
        inserted = await self._insert_once(
            TelegramUpdateReceipt, {"update_id": str(update.update_id)}, "update_id"
        )
        if not inserted:
            await self._session.rollback()
            return False

        message = update.message
        eligible = (
            message is not None
            and message.chat.type == "private"
            and message.from_user is not None
            and not message.from_user.is_bot
            and bool(message.text and message.text.strip())
        )
        self._session.add(
            TelegramUpdateProcessing(
                update_id=str(update.update_id),
                status="pending" if eligible else "processed",
                processed_at=None if eligible else datetime.now(UTC),
            )
        )
        if eligible:
            self._session.add(
                TelegramUpdatePayload(
                    update_id=str(update.update_id),
                    payload=update.model_dump(mode="json", by_alias=True),
                )
            )
        if message is None or message.chat.type != "private":
            await self._session.commit()
            return True

        if message.from_user is not None:
            staff = await self.get_active_staff(message.from_user.id)
            if staff is not None:
                # Staff commands are handled separately and must never create a
                # customer conversation or enter the qualification history.
                await self._session.commit()
                return True

        chat_id = str(message.chat.id)
        dialect = self._session.bind.dialect.name if self._session.bind else ""
        values = {
            "id": str(uuid4()),
            "channel": "telegram",
            "external_chat_id": chat_id,
            "external_user_id": str(message.from_user.id) if message.from_user else None,
            "username": message.from_user.username if message.from_user else None,
            "first_name": message.from_user.first_name if message.from_user else None,
        }
        if dialect == "postgresql":
            await self._session.execute(
                pg_insert(Conversation).values(**values).on_conflict_do_nothing(
                    index_elements=["channel", "external_chat_id"]
                )
            )
        elif dialect == "sqlite":
            await self._session.execute(
                sqlite_insert(Conversation).values(**values).on_conflict_do_nothing(
                    index_elements=["channel", "external_chat_id"]
                )
            )
        else:
            existing = await self._session.execute(
                select(Conversation.id).where(
                    Conversation.channel == "telegram",
                    Conversation.external_chat_id == chat_id,
                )
            )
            if existing.scalar_one_or_none() is None:
                self._session.add(Conversation(**values))
                await self._session.flush()

        result = await self._session.execute(
            select(Conversation).where(
                Conversation.channel == "telegram",
                Conversation.external_chat_id == chat_id,
            )
        )
        conversation = result.scalar_one()
        conversation.updated_at = datetime.now(UTC)
        if message.from_user is not None:
            conversation.external_user_id = str(message.from_user.id)
            conversation.username = message.from_user.username
            conversation.first_name = message.from_user.first_name

        duplicate = await self._session.execute(
            select(Message.id).where(
                Message.conversation_id == conversation.id,
                Message.external_message_id == str(message.message_id),
            )
        )
        if duplicate.scalar_one_or_none() is None:
            self._session.add(
                Message(
                    id=str(uuid4()),
                    conversation_id=conversation.id,
                    external_message_id=str(message.message_id),
                    direction="inbound",
                    text=message.text,
                    sent_at=datetime.fromtimestamp(message.date, tz=UTC),
                )
            )
        await self._session.commit()
        return True

    async def get_active_staff(self, telegram_user_id: int) -> StaffMember | None:
        return await self._session.scalar(
            select(StaffMember).where(
                StaffMember.telegram_user_id == telegram_user_id,
                StaffMember.is_active.is_(True),
            )
        )

    async def is_update_processed(self, update_id: str) -> bool:
        state = await self._session.get(TelegramUpdateProcessing, update_id)
        return state is not None and state.status == "processed"

    async def get_update_status(self, update_id: str) -> str | None:
        state = await self._session.get(TelegramUpdateProcessing, update_id)
        return state.status if state is not None else None

    async def get_update_payload(self, update_id: str) -> dict | None:
        return await self._session.scalar(
            select(TelegramUpdatePayload.payload).where(
                TelegramUpdatePayload.update_id == update_id
            )
        )

    async def claim_update(self, update_id: str) -> bool:
        now = datetime.now(UTC)
        stale_before = now - self.PROCESSING_LEASE
        statement = (
            update(TelegramUpdateProcessing)
            .where(
                TelegramUpdateProcessing.update_id == update_id,
                or_(
                    TelegramUpdateProcessing.status.in_(["pending", "failed"]),
                    (
                        (TelegramUpdateProcessing.status == "processing")
                        & (TelegramUpdateProcessing.claimed_at < stale_before)
                    ),
                ),
            )
            .values(
                status="processing",
                claimed_at=now,
                attempt_count=TelegramUpdateProcessing.attempt_count + 1,
                last_error=None,
            )
        )
        result = await self._session.execute(statement)
        await self._session.commit()
        return result.rowcount == 1

    async def mark_update_failed(self, update_id: str, error: str) -> None:
        await self._session.execute(
            update(TelegramUpdateProcessing)
            .where(
                TelegramUpdateProcessing.update_id == update_id,
                TelegramUpdateProcessing.status == "processing",
            )
            .values(status="failed", last_error=error[:1000], claimed_at=None)
        )
        await self._session.commit()

    async def mark_update_processed(self, update_id: str, *, commit: bool = True) -> None:
        state = await self._session.get(TelegramUpdateProcessing, update_id)
        if state is None:
            self._session.add(
                TelegramUpdateProcessing(
                    update_id=update_id,
                    status="processed",
                    processed_at=datetime.now(UTC),
                )
            )
        else:
            state.status = "processed"
            state.processed_at = datetime.now(UTC)
            state.claimed_at = None
            state.last_error = None
        payload = await self._session.get(TelegramUpdatePayload, update_id)
        if payload is not None:
            await self._session.delete(payload)
        if commit:
            await self._session.commit()

    async def get_telegram_conversation(self, chat_id: str) -> Conversation | None:
        result = await self._session.execute(
            select(Conversation).where(
                Conversation.channel == "telegram",
                Conversation.external_chat_id == chat_id,
            )
        )
        return result.scalar_one_or_none()

    async def get_recent_messages(
        self,
        conversation_id: str,
        *,
        exclude_external_message_id: str,
        limit: int = 10,
    ) -> list[Message]:
        result = await self._session.scalars(
            select(Message)
            .where(
                Message.conversation_id == conversation_id,
                Message.external_message_id != exclude_external_message_id,
                Message.text.is_not(None),
            )
            .order_by(desc(Message.sent_at))
            .limit(limit)
        )
        return list(reversed(result.all()))

    @staticmethod
    def _payload_hash(payload: dict) -> str:
        canonical = json.dumps(
            payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False
        ).encode("utf-8")
        return hashlib.sha256(canonical).hexdigest()

    async def save_agent_turn(
        self,
        *,
        conversation_id: str,
        update_id: str,
        qualification_state: dict,
        reply: str,
        actions: list[dict] | None = None,
    ) -> str:
        """Persist qualification, a customer reply draft, and approval proposals atomically."""
        conversation = await self._session.get(Conversation, conversation_id)
        if conversation is None:
            raise LookupError("Telegram conversation no longer exists")

        now = datetime.now(UTC)
        conversation.qualification_state = qualification_state
        conversation.updated_at = now

        # A new customer turn makes every earlier unreviewed or approved-but-
        # undispatched reply unsafe to send.
        pending_drafts = await self._session.scalars(
            select(ReplyDraft).where(
                ReplyDraft.conversation_id == conversation_id,
                ReplyDraft.status.in_(["pending", "approved"]),
            )
        )
        for old_draft in pending_drafts:
            old_draft.status = "stale"
            old_requests = await self._session.scalars(
                select(ApprovalRequest).where(
                    ApprovalRequest.reply_draft_id == old_draft.id,
                    ApprovalRequest.status.in_(["pending", "approved"]),
                )
            )
            for request in old_requests:
                request.status = "stale"
                request.updated_at = now
                outbox = await self._session.scalar(
                    select(OutboundMessage).where(
                        OutboundMessage.reply_draft_id == old_draft.id,
                        OutboundMessage.status == "pending",
                    )
                )
                if outbox is not None:
                    outbox.status = "cancelled"
                    outbox.updated_at = now

        draft = await self._session.scalar(
            select(ReplyDraft).where(ReplyDraft.source_update_id == update_id)
        )
        if draft is None:
            draft = ReplyDraft(
                id=str(uuid4()),
                conversation_id=conversation_id,
                source_update_id=update_id,
                body=reply,
                status="pending",
                conversation_updated_at=now,
            )
            self._session.add(draft)
            await self._session.flush()
            reply_payload = {
                "draft_id": draft.id,
                "conversation_id": conversation_id,
                "source_update_id": update_id,
                "body": reply,
                "conversation_updated_at": now.isoformat(),
            }
            self._session.add(
                ApprovalRequest(
                    id=str(uuid4()),
                    action_type="reply.send",
                    status="pending",
                    target_type="reply_draft",
                    target_id=draft.id,
                    conversation_id=conversation_id,
                    reply_draft_id=draft.id,
                    idempotency_key=f"reply.send:{update_id}",
                    payload=reply_payload,
                    payload_hash=self._payload_hash(reply_payload),
                )
            )
            self._session.add(
                AuditEvent(
                    id=str(uuid4()),
                    actor_type="system",
                    action="reply.draft_created",
                    entity_type="reply_draft",
                    entity_id=draft.id,
                    after_state={"status": "pending", "source_update_id": update_id},
                    metadata_json={"conversation_id": conversation_id},
                )
            )

        # A qualified enquiry is proposed for staff approval; no lead row is
        # created until an authorized staff member approves the exact snapshot.
        qualified = qualification_state.get("status") == "qualified"
        existing_lead = await self._session.scalar(
            select(Lead).where(Lead.conversation_id == conversation_id)
        )
        lead_action = "lead.update" if existing_lead is not None else "lead.create"
        pending_lead_requests = await self._session.scalars(
            select(ApprovalRequest).where(
                ApprovalRequest.conversation_id == conversation_id,
                ApprovalRequest.action_type.in_(["lead.create", "lead.update"]),
                ApprovalRequest.status == "pending",
            )
        )
        lead_payload = {
            key: qualification_state.get(key)
            for key in (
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
            )
        }
        lead_payload.update(
            {
                "conversation_id": conversation_id,
                "conversation_updated_at": now.isoformat(),
                "source_channel": conversation.channel,
                "status": "qualified",
            }
        )
        lead_hash = self._payload_hash(lead_payload)
        for request in pending_lead_requests:
            if not qualified or request.payload_hash != lead_hash:
                request.status = "stale"
                request.updated_at = now

        if qualified:
            idempotency_key = f"{lead_action}:{conversation_id}:{lead_hash}"
            existing_request = await self._session.scalar(
                select(ApprovalRequest).where(
                    ApprovalRequest.idempotency_key == idempotency_key
                )
            )
            if existing_request is None:
                request_id = str(uuid4())
                self._session.add(
                    ApprovalRequest(
                        id=request_id,
                        action_type=lead_action,
                        status="pending",
                        target_type="lead",
                        target_id=existing_lead.id if existing_lead else None,
                        conversation_id=conversation_id,
                        idempotency_key=idempotency_key,
                        payload=lead_payload,
                        payload_hash=lead_hash,
                    )
                )
                self._session.add(
                    AuditEvent(
                        id=str(uuid4()),
                        actor_type="system",
                        action="lead.approval_requested",
                        entity_type="lead",
                        entity_id=existing_lead.id if existing_lead else None,
                        approval_request_id=request_id,
                        after_state={"status": "pending", "payload_hash": lead_hash},
                        metadata_json={"conversation_id": conversation_id},
                    )
                )

        # The model may suggest only bounded CRM actions. They become immutable
        # approval requests; the model never executes a CRM write.
        if existing_lead is not None:
            for action in actions or []:
                action_type = action.get("action_type")
                if action_type == "opportunity.create":
                    title = action.get("title")
                    if not title:
                        continue
                    payload = {
                        "lead_id": existing_lead.id,
                        "title": title,
                        "service_name": (
                            action.get("service_name")
                            or qualification_state.get("service_interest")
                        ),
                        "amount": action.get("amount"),
                        "currency": action.get("currency") or "KES",
                        "stage": "discovery",
                        "conversation_id": conversation_id,
                        "conversation_updated_at": now.isoformat(),
                    }
                elif action_type == "follow_up.create":
                    due_at_value = action.get("due_at")
                    description = action.get("description")
                    if not due_at_value or not description:
                        continue
                    due_at = datetime.fromisoformat(due_at_value)
                    if due_at.tzinfo is None:
                        continue
                    due_at = due_at.astimezone(UTC)
                    if due_at <= now:
                        continue
                    payload = {
                        "lead_id": existing_lead.id,
                        "description": description,
                        "due_at": due_at.isoformat(),
                        "assigned_to_staff_id": None,
                        "conversation_id": conversation_id,
                        "conversation_updated_at": now.isoformat(),
                    }
                else:
                    continue

                payload_hash = self._payload_hash(payload)
                idempotency_key = f"{action_type}:{update_id}:{payload_hash}"
                existing_action = await self._session.scalar(
                    select(ApprovalRequest).where(
                        ApprovalRequest.idempotency_key == idempotency_key
                    )
                )
                if existing_action is not None:
                    continue
                request_id = str(uuid4())
                self._session.add(
                    ApprovalRequest(
                        id=request_id,
                        action_type=action_type,
                        status="pending",
                        target_type=(
                            "opportunity"
                            if action_type == "opportunity.create"
                            else "follow_up"
                        ),
                        conversation_id=conversation_id,
                        idempotency_key=idempotency_key,
                        payload=payload,
                        payload_hash=payload_hash,
                    )
                )
                self._session.add(
                    AuditEvent(
                        id=str(uuid4()),
                        actor_type="system",
                        action="agent.action_proposed",
                        entity_type="lead",
                        entity_id=existing_lead.id,
                        approval_request_id=request_id,
                        after_state={"status": "pending", "action_type": action_type},
                        metadata_json={"source_update_id": update_id},
                    )
                )

        await self.mark_update_processed(update_id, commit=False)
        await self._session.commit()
        return draft.id

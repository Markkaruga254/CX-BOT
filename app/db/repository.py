import hashlib
import json
import random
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
    StaffSession,
    TelegramUpdatePayload,
    TelegramUpdateProcessing,
    TelegramUpdateReceipt,
)
from app.integrations.telegram import TelegramUpdate
from app.services.staff_portal_routing import is_staff_portal_request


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
        if (
            message is None
            and update.callback_query is not None
            and update.callback_query.message is not None
        ):
            message = update.callback_query.message.model_copy(
                update={
                    "from_user": update.callback_query.from_user,
                    "text": update.callback_query.data,
                }
            )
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
            portal_request = (
                update.callback_query is not None
                or is_staff_portal_request(message.text or "")
            )
            if staff is not None or portal_request:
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
        staff = await self._session.scalar(
            select(StaffMember).where(
                StaffMember.telegram_user_id == telegram_user_id,
            )
        )
        if staff is None:
            return None
        if not staff.is_active:
            await self._session.execute(
                update(StaffSession)
                .where(
                    StaffSession.staff_id == staff.id,
                    StaffSession.revoked_at.is_(None),
                )
                .values(revoked_at=datetime.now(UTC))
            )
            await self._session.commit()
            return None
        # Legacy provisioned accounts without an email remain supported during
        # rollout. Email-linked accounts must hold a live, revocable session.
        if staff.email is not None:
            now = datetime.now(UTC)
            active_session = await self._session.scalar(
                select(StaffSession.id).where(
                    StaffSession.staff_id == staff.id,
                    StaffSession.revoked_at.is_(None),
                    StaffSession.expires_at > now,
                ).limit(1)
            )
            if active_session is None or not staff.auth_user_id:
                return None
        return staff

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
                    TelegramUpdateProcessing.status == "pending",
                    (
                        (TelegramUpdateProcessing.status == "failed")
                        & (TelegramUpdateProcessing.attempt_count < 5)
                        & (
                            TelegramUpdateProcessing.claimed_at.is_(None)
                            | (TelegramUpdateProcessing.claimed_at <= now)
                        )
                    ),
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
        result = await self._session.execute(
            statement.execution_options(synchronize_session=False)
        )
        await self._session.commit()
        return result.rowcount == 1

    async def mark_update_failed(self, update_id: str, error: str) -> None:
        state = await self._session.get(TelegramUpdateProcessing, update_id)
        if state is None or state.status != "processing":
            return
        # Reuse the lease timestamp as a durable retry-after value while failed;
        # no schema migration is needed. The worker and claim guard both enforce it.
        delay_seconds = min(2 ** max(state.attempt_count - 1, 0), 30)
        retry_after = datetime.now(UTC) + timedelta(
            seconds=delay_seconds + random.uniform(0, 1)
        )
        await self._session.execute(
            update(TelegramUpdateProcessing)
            .where(
                TelegramUpdateProcessing.update_id == update_id,
                TelegramUpdateProcessing.status == "processing",
            )
            .values(
                status="failed",
                last_error=error[:1000],
                claimed_at=retry_after,
            )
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
        """Persist qualification and queue one autonomous customer reply atomically."""
        conversation = await self._session.get(Conversation, conversation_id)
        if conversation is None:
            raise LookupError("Telegram conversation no longer exists")

        now = datetime.now(UTC)
        conversation.qualification_state = qualification_state
        conversation.updated_at = now

        # Qualified buying enquiries become staff-reviewable CRM proposals.
        # Customer messages never write directly to the leads table.
        if (
            qualification_state.get("status") == "qualified"
            and qualification_state.get("intent") == "buying"
        ):
            proposal_values = {
                "contact_name": qualification_state.get("contact_name"),
                "business_name": qualification_state.get("business_name"),
                "contact_phone": qualification_state.get("contact_phone"),
                "contact_email": qualification_state.get("contact_email"),
                "service_interest": qualification_state.get("service_interest"),
                "budget_range": qualification_state.get("budget_range"),
                "timeline": qualification_state.get("timeline"),
                "location": qualification_state.get("location"),
                "intent": "buying",
                "summary": qualification_state.get("summary") or "",
                "confidence": float(qualification_state.get("confidence") or 0.0),
                "source_channel": conversation.channel,
            }
            existing_lead = await self._session.scalar(
                select(Lead).where(Lead.conversation_id == conversation_id)
            )
            if existing_lead is None:
                action_type = "lead.create"
                target_id = None
                payload = {
                    "conversation_id": conversation_id,
                    **proposal_values,
                }
            else:
                action_type = "lead.update"
                target_id = existing_lead.id
                payload = {}
                for key, value in proposal_values.items():
                    if key in {"intent", "source_channel"}:
                        continue
                    current_value = (
                        existing_lead.qualification_confidence
                        if key == "confidence"
                        else getattr(existing_lead, key)
                    )
                    if current_value != value:
                        payload[key] = value

            if payload:
                payload_hash = self._payload_hash(payload)
                idempotency_key = f"{action_type}:{conversation_id}:{update_id}"
                existing_request = await self._session.scalar(
                    select(ApprovalRequest).where(
                        ApprovalRequest.idempotency_key == idempotency_key
                    )
                )
                if existing_request is None:
                    previous_proposals = list(
                        (
                            await self._session.scalars(
                                select(ApprovalRequest).where(
                                    ApprovalRequest.conversation_id == conversation_id,
                                    ApprovalRequest.action_type == action_type,
                                    ApprovalRequest.status == "pending",
                                )
                            )
                        ).all()
                    )
                    matching_pending = False
                    for previous in previous_proposals:
                        if previous.payload_hash == payload_hash:
                            matching_pending = True
                        else:
                            previous.status = "stale"
                            previous.updated_at = now

                    if not matching_pending:
                        self._session.add(
                            ApprovalRequest(
                                id=str(uuid4()),
                                action_type=action_type,
                                status="pending",
                                target_type="lead",
                                target_id=target_id,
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
                                action=f"{action_type}.proposed",
                                entity_type="lead",
                                entity_id=target_id,
                                after_state={
                                    "approval_status": "pending",
                                    "action_type": action_type,
                                },
                                metadata_json={
                                    "conversation_id": conversation_id,
                                    "idempotency_key": idempotency_key,
                                },
                            )
                        )

        # A new customer turn makes every earlier unreviewed or approved-but-
        # undispatched reply unsafe to send.
        pending_drafts = await self._session.scalars(
            select(ReplyDraft).where(
                ReplyDraft.conversation_id == conversation_id,
                ReplyDraft.status.in_(["pending", "approved", "queued"]),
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
                status="queued",
                conversation_updated_at=now,
            )
            self._session.add(draft)
            await self._session.flush()
            self._session.add(
                OutboundMessage(
                    id=str(uuid4()),
                    conversation_id=conversation_id,
                    reply_draft_id=draft.id,
                    approval_request_id=None,
                    status="pending",
                )
            )
            self._session.add(
                AuditEvent(
                    id=str(uuid4()),
                    actor_type="system",
                    action="reply.auto_queued",
                    entity_type="reply_draft",
                    entity_id=draft.id,
                    after_state={"status": "queued", "source_update_id": update_id},
                    metadata_json={
                        "conversation_id": conversation_id,
                        "execution_mode": "autonomous",
                    },
                )
            )

        # Customer replies remain autonomous. Qualified buying enquiries above
        # create approval proposals only; staff approval performs CRM writes.

        await self.mark_update_processed(update_id, commit=False)
        await self._session.commit()
        return draft.id

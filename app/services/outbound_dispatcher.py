from datetime import UTC, datetime
from uuid import uuid4

import httpx
from sqlalchemy import select

from app.db.database import Database
from app.db.models import (
    ApprovalRequest,
    AuditEvent,
    Conversation,
    Message,
    OutboundMessage,
    ReplyDraft,
)
from app.integrations.telegram import TelegramAPIError, TelegramClient


class OutboundMessageDispatcher:
    """Dispatch autonomous or legacy staff-approved replies through a durable outbox."""

    def __init__(self, *, database: Database, telegram: TelegramClient) -> None:
        self._database = database
        self._telegram = telegram

    async def dispatch(self, outbox_id: str) -> str:
        async with self._database.sessions() as session:
            outbox = await session.scalar(
                select(OutboundMessage)
                .where(OutboundMessage.id == outbox_id)
                .with_for_update()
            )
            if outbox is None:
                raise LookupError("Outbound message was not found")
            if outbox.status != "pending":
                return outbox.status

            draft = await session.get(ReplyDraft, outbox.reply_draft_id)
            conversation = await session.get(Conversation, outbox.conversation_id)
            approval = (
                await session.get(ApprovalRequest, outbox.approval_request_id)
                if outbox.approval_request_id
                else None
            )
            if (
                draft is None
                or conversation is None
                or draft.status not in {"queued", "approved"}
                or (
                    approval is not None
                    and approval.status not in {"approved", "executed"}
                )
            ):
                outbox.status = "cancelled"
                outbox.updated_at = datetime.now(UTC)
                await session.commit()
                return outbox.status

            if self._timestamp(conversation.updated_at) != self._timestamp(
                draft.conversation_updated_at
            ):
                outbox.status = "cancelled"
                outbox.updated_at = datetime.now(UTC)
                draft.status = "stale"
                draft.updated_at = datetime.now(UTC)
                if approval is not None:
                    approval.status = "stale"
                    approval.updated_at = datetime.now(UTC)
                await session.commit()
                return outbox.status

            # Persist the claim before the external call. If the process crashes
            # during delivery, status=sending is never retried automatically.
            outbox.status = "sending"
            outbox.attempt_count += 1
            outbox.updated_at = datetime.now(UTC)
            await session.commit()

        # Re-lock the conversation and hold that row lock through the send. A
        # newer inbound message either commits first (and makes this draft stale)
        # or waits until this already-approved reply has been delivered.
        async with self._database.sessions() as session:
            conversation = await session.scalar(
                select(Conversation)
                .where(Conversation.id == outbox.conversation_id)
                .with_for_update()
            )
            outbox = await session.get(OutboundMessage, outbox_id)
            draft = await session.get(ReplyDraft, outbox.reply_draft_id)
            approval = (
                await session.get(ApprovalRequest, outbox.approval_request_id)
                if outbox.approval_request_id
                else None
            )
            if outbox.status != "sending":
                return outbox.status
            if (
                conversation is None
                or draft is None
                or draft.status not in {"queued", "approved"}
                or (
                    approval is not None
                    and approval.status not in {"approved", "executed"}
                )
                or self._timestamp(conversation.updated_at)
                != self._timestamp(draft.conversation_updated_at)
            ):
                outbox.status = "cancelled"
                outbox.updated_at = datetime.now(UTC)
                if draft is not None and draft.status in {"queued", "approved"}:
                    draft.status = "stale"
                    draft.updated_at = datetime.now(UTC)
                if approval is not None and approval.status == "approved":
                    approval.status = "stale"
                    approval.updated_at = datetime.now(UTC)
                await session.commit()
                return outbox.status

            try:
                sent = await self._telegram.send_message(
                    int(conversation.external_chat_id), draft.body
                )
            except TelegramAPIError as exc:
                return await self._record_failure(
                    session,
                    outbox=outbox,
                    draft=draft,
                    approval=approval,
                    error=str(exc),
                    status="failed",
                )
            except httpx.HTTPStatusError as exc:
                status_code = exc.response.status_code
                outcome = "failed" if 400 <= status_code < 500 else "unknown"
                return await self._record_failure(
                    session,
                    outbox=outbox,
                    draft=draft,
                    approval=approval,
                    error=f"Telegram HTTP {status_code}",
                    status=outcome,
                )
            except Exception as exc:
                # The request may have reached Telegram before the connection
                # failed. Require manual reconciliation instead of risking a
                # duplicate customer message.
                return await self._record_failure(
                    session,
                    outbox=outbox,
                    draft=draft,
                    approval=approval,
                    error=f"{type(exc).__name__}: {exc}",
                    status="unknown",
                )

            now = datetime.now(UTC)
            message_id = str(sent["message_id"])
            session.add(
                Message(
                    id=str(uuid4()),
                    conversation_id=outbox.conversation_id,
                    external_message_id=message_id,
                    direction="outbound",
                    text=draft.body,
                    sent_at=now,
                )
            )
            outbox.status = "sent"
            outbox.telegram_message_id = message_id
            outbox.sent_at = now
            outbox.updated_at = now
            draft.status = "sent"
            draft.sent_message_id = message_id
            draft.updated_at = now
            if approval is not None:
                approval.status = "executed"
                approval.executed_at = now
                approval.updated_at = now
                approval.execution_result = {
                    **(approval.execution_result or {}),
                    "telegram_message_id": message_id,
                    "delivered_at": now.isoformat(),
                }
            session.add(
                AuditEvent(
                    id=str(uuid4()),
                    actor_type="system",
                    action="reply.sent",
                    entity_type="reply_draft",
                    entity_id=draft.id,
                    approval_request_id=approval.id if approval is not None else None,
                    after_state={"status": "sent", "telegram_message_id": message_id},
                    metadata_json={"outbox_id": outbox.id},
                )
            )
            await session.commit()
            return "sent"

    async def _record_failure(
        self,
        session,
        *,
        outbox: OutboundMessage,
        draft: ReplyDraft,
        approval: ApprovalRequest | None,
        error: str,
        status: str,
    ) -> str:
        now = datetime.now(UTC)
        outbox.status = status
        outbox.last_error = error[:1000]
        outbox.updated_at = now
        draft.status = "failed"
        draft.updated_at = now
        if status == "failed" and approval is not None:
            approval.status = "failed"
            approval.updated_at = now
        session.add(
            AuditEvent(
                id=str(uuid4()),
                actor_type="system",
                action=f"reply.delivery_{status}",
                entity_type="reply_draft",
                entity_id=draft.id,
                approval_request_id=approval.id if approval is not None else None,
                after_state={"outbox_status": status, "error": error[:1000]},
                metadata_json={"outbox_id": outbox.id},
            )
        )
        await session.commit()
        return status

    @staticmethod
    def _timestamp(value: datetime) -> str:
        if value.tzinfo is None:
            value = value.replace(tzinfo=UTC)
        return value.isoformat()

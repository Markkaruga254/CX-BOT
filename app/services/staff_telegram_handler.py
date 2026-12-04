import re
from datetime import UTC, datetime

from sqlalchemy import select

from app.db.database import Database
from app.db.models import ApprovalRequest, ReplyDraft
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
            "/help — show these commands"
        )

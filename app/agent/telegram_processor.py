# ruff: noqa: I001
from sqlalchemy import select

from app.agent.schemas import (
    ConversationMessage,
    QualificationExtraction,
    QualificationRequest,
)
from app.agent.service import LeadQualificationAgent
from app.db.database import Database
from app.db.models import OutboundMessage
from app.db.repository import ConversationRepository
from app.integrations.telegram import TelegramClient, TelegramUpdate
from app.services.outbound_dispatcher import OutboundMessageDispatcher
from app.services.staff_authentication import StaffLoginError
from app.services.staff_portal_routing import is_staff_command
from app.services.staff_telegram_handler import StaffTelegramHandler


STAFF_CALLBACK_COMMANDS = {
    "staff:dashboard": "/dashboard",
    "staff:customers": "/customers",
    "staff:leads": "/leads",
    "staff:pipeline": "/pipeline",
    "staff:followups": "/followups",
    "staff:approvals": "/inbox",
    "staff:help": "/start",
}
STAFF_INLINE_KEYBOARD = {
    "inline_keyboard": [
        [
            {"text": "Dashboard", "callback_data": "staff:dashboard"},
            {"text": "Customer inbox", "callback_data": "staff:customers"},
        ],
        [
            {"text": "Leads", "callback_data": "staff:leads"},
            {"text": "Pipeline", "callback_data": "staff:pipeline"},
        ],
        [
            {"text": "Follow-ups", "callback_data": "staff:followups"},
            {"text": "Approvals", "callback_data": "staff:approvals"},
        ],
        [{"text": "Help", "callback_data": "staff:help"}],
    ]
}


class UpdateAlreadyProcessing(RuntimeError):
    """The task arrived while another worker holds a live processing lease."""


class TelegramConversationProcessor:
    """Processes a customer update and autonomously delivers the generated reply."""

    def __init__(
        self,
        *,
        database: Database,
        agent: LeadQualificationAgent,
        telegram: TelegramClient,
        allowed_user_id: int | None,
        customer_access_mode: str = "allowlist",
        staff_authentication=None,
    ) -> None:
        self._database = database
        self._agent = agent
        self._telegram = telegram
        self._allowed_user_id = allowed_user_id
        self._customer_access_mode = customer_access_mode
        self._staff_authentication = staff_authentication
        self._dispatcher = OutboundMessageDispatcher(database=database, telegram=telegram)
        self._staff_handler = StaffTelegramHandler(
            database=database, dispatcher=self._dispatcher
        )

    async def dispatch_pending_outbox(self, *, batch_size: int = 5) -> list[str]:
        """Recover queued replies after a process restart without retrying uncertain sends."""
        async with self._database.sessions() as session:
            result = await session.scalars(
                select(OutboundMessage.id)
                .where(OutboundMessage.status == "pending")
                .order_by(OutboundMessage.created_at.asc())
                .limit(batch_size)
            )
            outbox_ids = list(result.all())

        outcomes = []
        for outbox_id in outbox_ids:
            outcomes.append(await self._dispatcher.dispatch(outbox_id))
        return outcomes

    async def _agency_context(self) -> str | None:
        from app.services.agency_context import AgencyContextService

        async with self._database.sessions() as session:
            return await AgencyContextService(session).build()

    async def process_update(self, update_id: str) -> str | None:
        async with self._database.sessions() as session:
            repository = ConversationRepository(session)
            if await repository.is_update_processed(update_id):
                return None
            payload = await repository.get_update_payload(update_id)
        if payload is None:
            raise LookupError(f"Persisted Telegram update {update_id} was not found")
        return await self._process(TelegramUpdate.model_validate(payload))

    async def process(self, update: TelegramUpdate) -> str | None:
        return await self._process(update)

    async def _process(self, update: TelegramUpdate) -> str | None:
        callback = update.callback_query
        is_callback_action = callback is not None
        if is_callback_action:
            if (
                callback.id is None
                or callback.message is None
                or callback.from_user is None
                or callback.message.chat.type != "private"
                or callback.from_user.is_bot
            ):
                if callback.id is not None:
                    await self._telegram.answer_callback_query(
                        callback.id,
                        text="This staff action is unavailable.",
                        show_alert=True,
                    )
                return None
            command = STAFF_CALLBACK_COMMANDS.get(callback.data or "")
            if command is None:
                await self._telegram.answer_callback_query(
                    callback.id, text="That menu action is no longer available.", show_alert=True
                )
                async with self._database.sessions() as session:
                    await ConversationRepository(session).mark_update_processed(
                        str(update.update_id)
                    )
                return None
            message = callback.message.model_copy(
                update={"from_user": callback.from_user, "text": command}
            )
            update = update.model_copy(
                update={"message": message, "callback_query": None}
            )
            await self._telegram.answer_callback_query(callback.id)
        else:
            message = update.message

        if (
            message is None
            or message.chat.type != "private"
            or message.from_user is None
            or message.from_user.is_bot
            or message.text is None
            or not message.text.strip()
        ):
            return None

        update_id = str(update.update_id)
        normalized_text = message.text.strip().lower()
        is_staff_auth_command = (
            normalized_text.split(maxsplit=1)[0].split("@", maxsplit=1)[0] == "/staff"
        )
        is_portal_entry_request = (
            is_staff_auth_command
            or normalized_text in {"/admin", "/portal"}
            or "admin portal" in normalized_text
            or "staff portal" in normalized_text
            or "staff dashboard" in normalized_text
        )
        if is_portal_entry_request and not is_callback_action:
            async with self._database.sessions() as session:
                repository = ConversationRepository(session)
                if not await repository.claim_update(update_id):
                    state = await repository.get_update_status(update_id)
                    if state == "processed":
                        return None
                    raise UpdateAlreadyProcessing(
                        f"Telegram staff-auth update {update_id} is already claimed"
                    )
            try:
                if is_portal_entry_request and not is_staff_auth_command:
                    response = (
                        "The CX-BOT staff portal requires an individually provisioned "
                        "staff account. "
                        "To sign in, send /staff login <work-email>. "
                        "Access is granted only to active, administrator-provisioned staff."
                    )
                elif self._staff_authentication is None:
                    response = (
                        "Staff sign-in is not configured yet. "
                        "Contact an administrator."
                    )
                else:
                    try:
                        response = await self._staff_authentication.handle_telegram_command(
                            telegram_user_id=message.from_user.id,
                            command_text=message.text.strip(),
                        )
                    except StaffLoginError as exc:
                        response = f"Staff sign-in could not be completed: {exc}"
                if normalized_text.startswith("/staff verify") and response.startswith(
                    "Signed in as "
                ):
                    await self._telegram.send_message(
                        message.chat.id, response, reply_markup=STAFF_INLINE_KEYBOARD
                    )
                else:
                    await self._telegram.send_message(message.chat.id, response)
                if normalized_text.startswith("/staff verify"):
                    try:
                        await self._telegram.delete_message(
                            message.chat.id, message.message_id
                        )
                    except Exception:
                        # Authentication succeeds independently of Telegram's
                        # best-effort deletion support.
                        pass
                async with self._database.sessions() as session:
                    await ConversationRepository(session).mark_update_processed(update_id)
                return response
            except Exception as exc:
                async with self._database.sessions() as session:
                    await ConversationRepository(session).mark_update_failed(
                        update_id, f"{type(exc).__name__}: {exc}"
                    )
                raise

        async with self._database.sessions() as session:
            repository = ConversationRepository(session)
            staff = await repository.get_active_staff(message.from_user.id)

        if staff is None and is_staff_command(normalized_text):
            response = (
                "This staff command requires an active staff session. "
                "Sign in with /staff login <work-email>."
            )
            await self._telegram.send_message(message.chat.id, response)
            async with self._database.sessions() as session:
                await ConversationRepository(session).mark_update_processed(update_id)
            return response

        if staff is not None:
            async with self._database.sessions() as session:
                repository = ConversationRepository(session)
                if not await repository.claim_update(update_id):
                    state = await repository.get_update_status(update_id)
                    if state == "processed":
                        return None
                    raise UpdateAlreadyProcessing(
                        f"Telegram staff update {update_id} is already claimed"
                    )
            try:
                response = await self._staff_handler.handle(update)
                await self._telegram.send_message(
                    message.chat.id, response, reply_markup=STAFF_INLINE_KEYBOARD
                )
                async with self._database.sessions() as session:
                    await ConversationRepository(session).mark_update_processed(
                        update_id
                    )
                return response
            except Exception as exc:
                async with self._database.sessions() as session:
                    await ConversationRepository(session).mark_update_failed(
                        update_id, f"{type(exc).__name__}: {exc}"
                    )
                raise

        if (
            self._customer_access_mode == "allowlist"
            and message.from_user.id != self._allowed_user_id
        ):
            async with self._database.sessions() as session:
                await ConversationRepository(session).mark_update_processed(update_id)
            return None

        async with self._database.sessions() as session:
            repository = ConversationRepository(session)
            if not await repository.claim_update(update_id):
                state = await repository.get_update_status(update_id)
                if state == "processed":
                    return None
                raise UpdateAlreadyProcessing(
                    f"Telegram update {update_id} is currently claimed or not retryable"
                )
            try:
                conversation = await repository.get_telegram_conversation(str(message.chat.id))
                if conversation is None:
                    raise LookupError("Persisted Telegram conversation was not found")
                previous = (
                    QualificationExtraction.model_validate(conversation.qualification_state)
                    if conversation.qualification_state
                    else None
                )
                conversation_id = conversation.id
                prior_messages = await repository.get_recent_messages(
                    conversation_id,
                    exclude_external_message_id=str(message.message_id),
                )
                history = [
                    ConversationMessage(
                        role="customer" if item.direction == "inbound" else "assistant",
                        text=item.text or "",
                    )
                    for item in prior_messages
                ]
            except Exception as exc:
                await repository.mark_update_failed(
                    update_id, f"{type(exc).__name__}: {exc}"
                )
                raise

        try:
            result = await self._agent.handle(
                QualificationRequest(
                    conversation_id=conversation_id,
                    message=message.text.strip(),
                    previous_state=previous,
                    history=history,
                ),
                agency_context=await self._agency_context(),
            )
            async with self._database.sessions() as session:
                draft_id = await ConversationRepository(session).save_agent_turn(
                    conversation_id=result.conversation_id,
                    update_id=update_id,
                    qualification_state=result.qualification.model_dump(),
                    reply=result.reply,
                    actions=[],
                )
                outbox_id = await session.scalar(
                    select(OutboundMessage.id).where(
                        OutboundMessage.reply_draft_id == draft_id
                    )
                )
            if outbox_id is not None:
                await self._dispatcher.dispatch(outbox_id)
            return result.reply
        except Exception as exc:
            async with self._database.sessions() as session:
                await ConversationRepository(session).mark_update_failed(
                    update_id, f"{type(exc).__name__}: {exc}"
                )
            raise

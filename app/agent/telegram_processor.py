from app.agent.schemas import QualificationExtraction, QualificationRequest
from app.agent.service import LeadQualificationAgent
from app.db.database import Database
from app.db.repository import ConversationRepository
from app.integrations.telegram import TelegramClient, TelegramUpdate


class TelegramConversationProcessor:
    """Processes one claimed private-chat update and sends its qualification reply."""

    def __init__(
        self,
        *,
        database: Database,
        agent: LeadQualificationAgent,
        telegram: TelegramClient,
    ) -> None:
        self._database = database
        self._agent = agent
        self._telegram = telegram

    async def process(self, update: TelegramUpdate) -> str | None:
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
        async with self._database.sessions() as session:
            repository = ConversationRepository(session)
            if not await repository.claim_update(update_id):
                return None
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
                )
            )
            sent = await self._telegram.send_message(message.chat.id, result.reply)
            telegram_message_id = str(sent["message_id"])
            async with self._database.sessions() as session:
                await ConversationRepository(session).save_agent_reply(
                    conversation_id=result.conversation_id,
                    update_id=update_id,
                    qualification_state=result.qualification.model_dump(),
                    reply=result.reply,
                    external_message_id=telegram_message_id,
                )
            return result.reply
        except Exception as exc:
            async with self._database.sessions() as session:
                await ConversationRepository(session).mark_update_failed(
                    update_id, f"{type(exc).__name__}: {exc}"
                )
            raise

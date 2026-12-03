from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Conversation, Message, TelegramUpdateReceipt
from app.integrations.telegram import TelegramUpdate


class ConversationRepository:
    """Durable Telegram inbox. A receipt and its message commit atomically."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def record_telegram_update(self, update: TelegramUpdate) -> bool:
        update_key = str(update.update_id)
        existing = await self._session.get(TelegramUpdateReceipt, update_key)
        if existing is not None:
            return False

        self._session.add(TelegramUpdateReceipt(update_id=update_key))
        message = update.message
        if message is None:
            await self._session.commit()
            return True

        chat_id = str(message.chat.id)
        result = await self._session.execute(
            select(Conversation).where(
                Conversation.channel == "telegram",
                Conversation.external_chat_id == chat_id,
            )
        )
        conversation = result.scalar_one_or_none()
        user = message.from_user
        if conversation is None:
            conversation = Conversation(
                id=str(uuid4()),
                channel="telegram",
                external_chat_id=chat_id,
                external_user_id=str(user.id) if user else None,
                username=user.username if user else None,
                first_name=user.first_name if user else None,
            )
            self._session.add(conversation)
        elif user is not None:
            conversation.external_user_id = str(user.id)
            conversation.username = user.username
            conversation.first_name = user.first_name

        duplicate = await self._session.execute(
            select(Message.id).where(
                Message.conversation_id == conversation.id,
                Message.external_message_id == str(message.message_id),
            )
        )
        if duplicate.scalar_one_or_none() is None:
            sent_at = datetime.fromtimestamp(message.date, tz=UTC)
            self._session.add(
                Message(
                    id=str(uuid4()),
                    conversation=conversation,
                    external_message_id=str(message.message_id),
                    direction="inbound",
                    text=message.text,
                    sent_at=sent_at,
                )
            )

        await self._session.commit()
        return True

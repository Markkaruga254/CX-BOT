from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import (\n    Conversation,\n    Message,\n    TelegramUpdateProcessing,\n    TelegramUpdateReceipt,\n)
from app.integrations.telegram import TelegramUpdate


class ConversationRepository:
    """Durable Telegram inbox and conversation state."""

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
        if message is None or message.chat.type != "private":
            await self.mark_update_processed(str(update.update_id), commit=False)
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
        if not message.text or not message.text.strip():
            await self.mark_update_processed(str(update.update_id), commit=False)
        await self._session.commit()
        return True

    async def is_update_processed(self, update_id: str) -> bool:
        state = await self._session.get(TelegramUpdateProcessing, update_id)
        return state is not None and state.status == "processed"

    async def mark_update_processed(self, update_id: str, *, commit: bool = True) -> None:
        state = await self._session.get(TelegramUpdateProcessing, update_id)
        if state is None:
            self._session.add(TelegramUpdateProcessing(update_id=update_id, status="processed"))
        else:
            state.status = "processed"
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

    async def save_agent_reply(
        self,
        *,
        conversation_id: str,
        update_id: str,
        qualification_state: dict,
        reply: str,
        external_message_id: str,
    ) -> None:
        conversation = await self._session.get(Conversation, conversation_id)
        if conversation is None:
            raise LookupError("Telegram conversation no longer exists")
        conversation.qualification_state = qualification_state
        self._session.add(
            Message(
                id=str(uuid4()),
                conversation_id=conversation_id,
                external_message_id=external_message_id,
                direction="outbound",
                text=reply,
                sent_at=datetime.now(UTC),
            )
        )
        await self.mark_update_processed(update_id, commit=False)
        await self._session.commit()

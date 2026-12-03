from datetime import UTC, datetime

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.db.models import Base, Conversation, Message, TelegramUpdateReceipt
from app.db.repository import ConversationRepository
from app.integrations.telegram import TelegramUpdate


@pytest.fixture
async def session_factory():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    yield factory
    await engine.dispose()


def telegram_update(update_id: int = 101, message_id: int = 5) -> TelegramUpdate:
    return TelegramUpdate.model_validate(
        {
            "update_id": update_id,
            "message": {
                "message_id": message_id,
                "date": int(datetime(2026, 12, 3, tzinfo=UTC).timestamp()),
                "from": {"id": 77, "first_name": "Asha", "username": "asha"},
                "chat": {"id": 77, "type": "private"},
                "text": "I need marketing support",
            },
        }
    )


@pytest.mark.asyncio
async def test_records_conversation_message_and_update_receipt(session_factory):
    async with session_factory() as session:
        repository = ConversationRepository(session)
        assert await repository.record_telegram_update(telegram_update()) is True

        conversations = (await session.execute(select(Conversation))).scalars().all()
        messages = (await session.execute(select(Message))).scalars().all()
        receipts = (await session.execute(select(TelegramUpdateReceipt))).scalars().all()

        assert len(conversations) == 1
        assert conversations[0].external_chat_id == "77"
        assert conversations[0].username == "asha"
        assert len(messages) == 1
        assert messages[0].text == "I need marketing support"
        assert messages[0].direction == "inbound"
        assert len(receipts) == 1


@pytest.mark.asyncio
async def test_duplicate_update_is_idempotent(session_factory):
    async with session_factory() as session:
        repository = ConversationRepository(session)
        update = telegram_update()
        assert await repository.record_telegram_update(update) is True
        assert await repository.record_telegram_update(update) is False
        count = await session.scalar(select(func.count()).select_from(Message))
        assert count == 1


@pytest.mark.asyncio
async def test_multiple_messages_share_one_conversation(session_factory):
    async with session_factory() as session:
        repository = ConversationRepository(session)
        assert await repository.record_telegram_update(telegram_update(101, 5)) is True
        assert await repository.record_telegram_update(telegram_update(102, 6)) is True
        conversation_count = await session.scalar(
            select(func.count()).select_from(Conversation)
        )
        message_count = await session.scalar(select(func.count()).select_from(Message))
        assert conversation_count == 1
        assert message_count == 2


@pytest.mark.asyncio
async def test_non_message_update_is_still_deduplicated(session_factory):
    async with session_factory() as session:
        repository = ConversationRepository(session)
        update = TelegramUpdate.model_validate({"update_id": 999, "callback_query": {}})
        assert await repository.record_telegram_update(update) is True
        assert await repository.record_telegram_update(update) is False
        count = await session.scalar(select(func.count()).select_from(Conversation))
        assert count == 0

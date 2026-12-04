import httpx
import pytest
from sqlalchemy import select

from app.agent.crm import MockCRM
from app.agent.schemas import QualificationExtraction
from app.agent.service import LeadQualificationAgent
from app.agent.telegram_processor import TelegramConversationProcessor
from app.db.database import Database
from app.db.models import Conversation, Message, TelegramUpdatePayload, TelegramUpdateProcessing
from app.db.repository import ConversationRepository
from app.integrations.telegram import TelegramClient, TelegramUpdate


class FakeProvider:
    async def extract(self, *, message, previous_state):
        return QualificationExtraction(
            service_interest="social media marketing",
            intent="researching",
            summary="Interested in marketing services",
        )


def make_update(update_id: int = 777) -> TelegramUpdate:
    return TelegramUpdate.model_validate(
        {
            "update_id": update_id,
            "message": {
                "message_id": 31,
                "date": 1796256000,
                "from": {"id": 88, "first_name": "Nia"},
                "chat": {"id": 88, "type": "private"},
                "text": "I need social media marketing",
            },
        }
    )


@pytest.mark.asyncio
async def test_processor_qualifies_persists_and_sends_reply_once():
    database = Database("sqlite+aiosqlite:///:memory:")
    await database.initialize()
    update = make_update()
    async with database.sessions() as session:
        await ConversationRepository(session).record_telegram_update(update)

    requests = []

    def telegram_handler(request):
        requests.append(request)
        return httpx.Response(
            200,
            json={
                "ok": True,
                "result": {
                    "message_id": 901,
                    "chat": {"id": 88},
                    "text": "What is your name?",
                },
            },
        )

    client = TelegramClient("test-token", transport=httpx.MockTransport(telegram_handler))
    agent = LeadQualificationAgent(FakeProvider(), MockCRM())
    processor = TelegramConversationProcessor(
        database=database, agent=agent, telegram=client, allowed_user_id=88
    )

    try:
        reply = await processor.process_update(str(update.update_id))
        assert reply == "What name or phone number should our team use to reach you?"
        assert await processor.process_update(str(update.update_id)) is None
        assert len(requests) == 1
        assert requests[0].url.path.endswith("/sendMessage")
        async with database.sessions() as session:
            conversation = await session.scalar(select(Conversation))
            assert conversation.qualification_state["service_interest"] == "social media marketing"
            messages = (await session.scalars(select(Message))).all()
            assert len(messages) == 2
            receipt = await session.get(TelegramUpdateProcessing, "777")
            assert receipt.status == "processed"
            assert await session.get(TelegramUpdatePayload, "777") is None
            assert receipt.attempt_count == 1
            assert receipt.processed_at is not None
    finally:
        await database.close()


@pytest.mark.asyncio
async def test_update_claim_is_exclusive_and_failed_work_can_retry():
    database = Database("sqlite+aiosqlite:///:memory:")
    await database.initialize()
    async with database.sessions() as session:
        repository = ConversationRepository(session)
        await repository.record_telegram_update(make_update(778))
    try:
        async with database.sessions() as session:
            repository = ConversationRepository(session)
            assert await repository.claim_update("778") is True
        async with database.sessions() as session:
            repository = ConversationRepository(session)
            assert await repository.claim_update("778") is False
            await repository.mark_update_failed("778", "temporary provider failure")
        async with database.sessions() as session:
            repository = ConversationRepository(session)
            assert await repository.claim_update("778") is True
            state = await session.get(TelegramUpdateProcessing, "778")
            assert state.attempt_count == 2
            assert state.status == "processing"
            assert state.last_error is None
    finally:
        await database.close()


@pytest.mark.asyncio
async def test_processor_ignores_non_private_and_bot_messages():
    database = Database("sqlite+aiosqlite:///:memory:")
    await database.initialize()
    client = TelegramClient(
        "test-token",
        transport=httpx.MockTransport(
            lambda request: httpx.Response(
                200, json={"ok": True, "result": {"message_id": 1}}
            )
        ),
    )
    processor = TelegramConversationProcessor(
        database=database,
        agent=LeadQualificationAgent(FakeProvider(), MockCRM()),
        telegram=client,
        allowed_user_id=88,
    )
    group = TelegramUpdate.model_validate(
        {
            "update_id": 1,
            "message": {
                "message_id": 1,
                "date": 1,
                "from": {"id": 1},
                "chat": {"id": -1, "type": "group"},
                "text": "hello",
            },
        }
    )
    bot_message = TelegramUpdate.model_validate(
        {
            "update_id": 2,
            "message": {
                "message_id": 2,
                "date": 1,
                "from": {"id": 2, "is_bot": True},
                "chat": {"id": 2, "type": "private"},
                "text": "hello",
            },
        }
    )
    unauthorized = TelegramUpdate.model_validate(
        {
            "update_id": 3,
            "message": {
                "message_id": 3,
                "date": 1,
                "from": {"id": 999, "first_name": "Not allowed"},
                "chat": {"id": 999, "type": "private"},
                "text": "please qualify me",
            },
        }
    )
    try:
        assert await processor.process(group) is None
        assert await processor.process(bot_message) is None
        assert await processor.process(unauthorized) is None
    finally:
        await database.close()

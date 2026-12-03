import httpx
import pytest
from sqlalchemy import func, select

from app.agent.crm import MockCRM
from app.agent.schemas import QualificationExtraction, QualificationState
from app.agent.service import LeadQualificationAgent
from app.agent.telegram_processor import TelegramConversationProcessor
from app.db.database import Database
from app.db.models import Conversation, Message, TelegramUpdateReceipt
from app.integrations.telegram import TelegramClient, TelegramUpdate


class FakeProvider:
    async def extract(self, *, message, previous_state):
        return QualificationExtraction(
            service_interest="social media marketing",
            intent="researching",
            summary="Interested in marketing services",
        )


@pytest.mark.asyncio
async def test_processor_qualifies_persists_and_sends_reply():
    database = Database("sqlite+aiosqlite:///:memory:")
    await database.initialize()
    update = TelegramUpdate.model_validate({
        "update_id": 777,
        "message": {
            "message_id": 31,
            "date": 1796256000,
            "from": {"id": 88, "first_name": "Nia"},
            "chat": {"id": 88, "type": "private"},
            "text": "I need social media marketing",
        },
    })
    async with database.sessions() as session:
        from app.db.repository import ConversationRepository
        await ConversationRepository(session).record_telegram_update(update)

    requests = []
    def telegram_handler(request):
        requests.append(request)
        return httpx.Response(200, json={
            "ok": True,
            "result": {"message_id": 901, "chat": {"id": 88}, "text": "What is your timeline?"},
        })

    client = TelegramClient("test-token", transport=httpx.MockTransport(telegram_handler))
    agent = LeadQualificationAgent(FakeProvider(), MockCRM())
    processor = TelegramConversationProcessor(database=database, agent=agent, telegram=client)

    try:
        reply = await processor.process(update)
        assert reply == "When are you hoping to get started?"
        assert len(requests) == 1
        assert requests[0].url.path.endswith("/sendMessage")
        async with database.sessions() as session:
            conversation = await session.scalar(select(Conversation))
            assert conversation.qualification_state["service_interest"] == "social media marketing"
            messages = (await session.scalars(select(Message).order_by(Message.direction))).all()
            assert len(messages) == 2
            receipt = await session.get(TelegramUpdateReceipt, "777")
            assert receipt.status == "processed"
    finally:
        await database.close()


@pytest.mark.asyncio
async def test_processor_ignores_non_private_and_bot_messages():
    database = Database("sqlite+aiosqlite:///:memory:")
    await database.initialize()
    client = TelegramClient("test-token", transport=httpx.MockTransport(
        lambda request: httpx.Response(200, json={"ok": True, "result": {"message_id": 1}})
    ))
    processor = TelegramConversationProcessor(
        database=database,
        agent=LeadQualificationAgent(FakeProvider(), MockCRM()),
        telegram=client,
    )
    group = TelegramUpdate.model_validate({
        "update_id": 1,
        "message": {
            "message_id": 1, "date": 1, "from": {"id": 1},
            "chat": {"id": -1, "type": "group"}, "text": "hello",
        },
    })
    assert await processor.process(group) is None
    await database.close()

import httpx
import pytest
from sqlalchemy import select

from app.agent.provider import GeminiQualificationProvider
from app.agent.service import LeadQualificationAgent
from app.agent.telegram_processor import TelegramConversationProcessor
from app.db.database import Database
from app.db.models import Conversation, TelegramUpdateProcessing
from app.db.repository import ConversationRepository
from app.integrations.telegram import TelegramClient, TelegramUpdate


class UnusedProvider:
    async def extract(self, *, message, previous_state):
        raise AssertionError("Staff portal requests must not reach the customer AI")


@pytest.mark.asyncio
async def test_natural_staff_portal_request_never_enters_customer_agent():
    database = Database("sqlite+aiosqlite:///:memory:")
    await database.initialize()
    update = TelegramUpdate.model_validate(
        {
            "update_id": 80101,
            "message": {
                "message_id": 101,
                "date": 1796428800,
                "from": {"id": 801, "first_name": "Staff Candidate"},
                "chat": {"id": 801, "type": "private"},
                "text": "I want to access the admin portal",
            },
        }
    )
    sent = []

    def telegram_handler(request):
        sent.append(request)
        return httpx.Response(
            200,
            json={"ok": True, "result": {"message_id": 1, "chat": {"id": 801}}},
        )

    telegram = TelegramClient(
        "test-token", transport=httpx.MockTransport(telegram_handler)
    )
    try:
        async with database.sessions() as session:
            await ConversationRepository(session).record_telegram_update(update)
        processor = TelegramConversationProcessor(
            database=database,
            agent=LeadQualificationAgent(UnusedProvider()),
            telegram=telegram,
            allowed_user_id=None,
            customer_access_mode="public",
        )
        response = await processor.process_update(str(update.update_id))
        assert response is not None
        assert "/staff login <work-email>" in response
        assert len(sent) == 1
        async with database.sessions() as session:
            assert await session.scalar(select(Conversation.id)) is None
            processing = await session.get(TelegramUpdateProcessing, "80101")
            assert processing.status == "processed"
    finally:
        await database.close()

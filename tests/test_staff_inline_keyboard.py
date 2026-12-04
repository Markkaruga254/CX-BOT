import json
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import select

from app.agent.service import LeadQualificationAgent
from app.agent.telegram_processor import TelegramConversationProcessor
from app.db.database import Database
from app.db.models import Conversation, StaffMember, TelegramUpdateProcessing
from app.db.repository import ConversationRepository
from app.integrations.telegram import TelegramClient, TelegramUpdate


class UnusedProvider:
    async def extract(self, *, message, previous_state):
        raise AssertionError("Inline staff actions must not reach customer AI")


@pytest.mark.asyncio
async def test_inline_dashboard_callback_runs_staff_handler_and_shows_menu():
    database = Database("sqlite+aiosqlite:///:memory:")
    await database.initialize()
    requests = []
    telegram_id = 7771

    def telegram_handler(request):
        requests.append((request.url.path.rsplit("/", 1)[-1], json.loads(request.content)))
        if request.url.path.endswith("/answerCallbackQuery"):
            return httpx.Response(200, json={"ok": True, "result": True})
        return httpx.Response(
            200,
            json={
                "ok": True,
                "result": {"message_id": 100, "chat": {"id": telegram_id}},
            },
        )

    telegram = TelegramClient(
        "test-token", transport=httpx.MockTransport(telegram_handler)
    )
    update = TelegramUpdate.model_validate(
        {
            "update_id": 777101,
            "callback_query": {
                "id": "callback-777101",
                "from": {"id": telegram_id, "first_name": "Sales Agent"},
                "message": {
                    "message_id": 501,
                    "date": 1796428800,
                    "chat": {"id": telegram_id, "type": "private"},
                    "text": "CX-BOT staff menu",
                },
                "data": "staff:dashboard",
            },
        }
    )
    async with database.sessions() as session:
        session.add(
            StaffMember(
                id=str(uuid4()),
                telegram_user_id=telegram_id,
                display_name="Sales Agent",
                role="sales",
                is_active=True,
            )
        )
        await session.commit()
        await ConversationRepository(session).record_telegram_update(update)

    processor = TelegramConversationProcessor(
        database=database,
        agent=LeadQualificationAgent(UnusedProvider()),
        telegram=telegram,
        allowed_user_id=None,
        customer_access_mode="public",
    )
    try:
        response = await processor.process_update("777101")
        assert "staff dashboard" in response.lower()
        assert [name for name, _ in requests] == ["answerCallbackQuery", "sendMessage"]
        sent = requests[-1][1]
        assert sent["chat_id"] == telegram_id
        assert sent["reply_markup"]["inline_keyboard"]
        async with database.sessions() as session:
            assert await session.scalar(select(Conversation.id)) is None
            processing = await session.get(TelegramUpdateProcessing, "777101")
            assert processing.status == "processed"
    finally:
        await database.close()

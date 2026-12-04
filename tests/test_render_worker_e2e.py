import asyncio

import httpx
import pytest
from fastapi import FastAPI
from pydantic import SecretStr
from sqlalchemy import select

from app.agent.schemas import AgentTurn, QualificationExtraction
from app.agent.service import LeadQualificationAgent
from app.agent.telegram_processor import TelegramConversationProcessor
from app.api.telegram import router as telegram_router
from app.config import Settings
from app.db.database import Database
from app.db.models import (
    ApprovalRequest,
    OutboundMessage,
    ReplyDraft,
    TelegramUpdatePayload,
    TelegramUpdateProcessing,
)
from app.services.telegram_worker import run_telegram_worker


class FakeProvider:
    def __init__(self):
        self.called = asyncio.Event()

    async def respond(
        self, *, message, previous_state, history, agency_context=None
    ):
        self.called.set()
        return AgentTurn(
            reply="Thanks for your interest. Which service would you like to explore?",
            extraction=QualificationExtraction(
                intent="researching",
                summary="Customer asked about agency services.",
                confidence=0.95,
            ),
        )


class FakeTelegram:
    def __init__(self):
        self.sent_messages = []

    async def send_message(self, chat_id, text):
        self.sent_messages.append((chat_id, text))
        return {"message_id": 1000 + len(self.sent_messages)}


@pytest.mark.asyncio
async def test_render_worker_processes_telegram_update_and_sends_autonomous_reply(
    monkeypatch, tmp_path
):
    import app.api.telegram as telegram_module

    monkeypatch.setattr(
        telegram_module,
        "get_settings",
        lambda: Settings(
            _env_file=None,
            telegram_webhook_secret=SecretStr("webhook-secret"),
            telegram_agent_enabled=True,
            telegram_customer_access_mode="public",
        ),
    )
    database = Database(f"sqlite+aiosqlite:///{tmp_path / 'cxbot.db'}")
    await database.initialize()
    provider = FakeProvider()
    telegram = FakeTelegram()
    processor = TelegramConversationProcessor(
        database=database,
        agent=LeadQualificationAgent(provider=provider),
        telegram=telegram,
        allowed_user_id=None,
        customer_access_mode="public",
    )
    app = FastAPI()
    app.include_router(telegram_router, prefix="/api/v1")
    app.state.database = database
    worker = None
    payload = {
        "update_id": 987654,
        "message": {
            "message_id": 41,
            "date": 1796256000,
            "from": {"id": 987, "first_name": "Demo Customer"},
            "chat": {"id": 987, "type": "private"},
            "text": "I want to learn about your marketing services",
        },
    }

    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            response = await client.post(
                "/api/v1/webhooks/telegram",
                json=payload,
                headers={"X-Telegram-Bot-Api-Secret-Token": "webhook-secret"},
            )

        assert response.status_code == 202
        assert response.json()["status"] == "queued"
        async with database.sessions() as session:
            stored_payload = await session.get(TelegramUpdatePayload, "987654")
            assert stored_payload is not None

        worker = asyncio.create_task(
            run_telegram_worker(
                database=database,
                processor=processor,
                poll_interval=0.01,
            )
        )
        await asyncio.wait_for(provider.called.wait(), timeout=2)

        async def wait_until_processed():
            for _ in range(100):
                async with database.sessions() as session:
                    state = await session.get(TelegramUpdateProcessing, "987654")
                    outbox = await session.scalar(select(OutboundMessage))
                    if (
                        state is not None
                        and state.status == "processed"
                        and outbox is not None
                        and outbox.status == "sent"
                    ):
                        return
                await asyncio.sleep(0.01)
            raise AssertionError("Telegram update was not marked processed")

        await wait_until_processed()
        async with database.sessions() as session:
            drafts = list((await session.scalars(select(ReplyDraft))).all())
            approvals = list((await session.scalars(select(ApprovalRequest))).all())

        assert len(drafts) == 1
        assert drafts[0].status == "sent"
        assert approvals == []
        async with database.sessions() as session:
            outbox = await session.scalar(select(OutboundMessage))
            assert outbox.status == "sent"
            assert outbox.approval_request_id is None
        assert len(telegram.sent_messages) == 1
    finally:
        if worker is not None:
            worker.cancel()
            await asyncio.gather(worker, return_exceptions=True)
        await database.close()

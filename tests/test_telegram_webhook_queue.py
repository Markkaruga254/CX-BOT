import httpx
import pytest
from fastapi import FastAPI
from pydantic import SecretStr

from app.api.telegram import router as telegram_router
from app.config import Settings
from app.db.database import Database
from app.db.models import TelegramUpdatePayload, TelegramUpdateProcessing


@pytest.mark.asyncio
async def test_telegram_webhook_persists_for_postgres_worker_and_deduplicates(monkeypatch):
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
    database = Database("sqlite+aiosqlite:///:memory:")
    await database.initialize()
    app = FastAPI()
    app.include_router(telegram_router, prefix="/api/v1")
    app.state.database = database

    payload = {
        "update_id": 987,
        "message": {
            "message_id": 52,
            "date": 1796256000,
            "from": {"id": 22, "first_name": "Asha"},
            "chat": {"id": 22, "type": "private"},
            "text": "I need help with marketing",
        },
    }
    headers = {"X-Telegram-Bot-Api-Secret-Token": "webhook-secret"}

    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            response = await client.post(
                "/api/v1/webhooks/telegram", json=payload, headers=headers
            )
            duplicate = await client.post(
                "/api/v1/webhooks/telegram", json=payload, headers=headers
            )

        assert response.status_code == 202
        assert response.json()["status"] == "queued"
        assert duplicate.status_code == 202
        assert duplicate.json()["status"] == "duplicate"
        async with database.sessions() as session:
            state = await session.get(TelegramUpdateProcessing, "987")
            assert state.status == "pending"
            stored_payload = await session.get(TelegramUpdatePayload, "987")
            assert stored_payload.payload["message"]["text"] == "I need help with marketing"
    finally:
        await database.close()

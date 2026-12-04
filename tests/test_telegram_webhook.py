# ruff: noqa: I001
import httpx
import pytest
from pydantic import SecretStr
from sqlalchemy import func, select

from app.api import telegram as telegram_api
from app.config import Settings
from app.db.database import Database
from app.db.models import Message
from app.main import app


PAYLOAD = {
    "update_id": 501,
    "message": {
        "message_id": 25,
        "date": 1796256000,
        "from": {"id": 88, "first_name": "Nia"},
        "chat": {"id": 88, "type": "private"},
        "text": "I am interested in your marketing services",
    },
}


@pytest.mark.asyncio
async def test_webhook_persists_before_ack_and_deduplicates(monkeypatch):
    database = Database("sqlite+aiosqlite:///:memory:")
    await database.initialize()
    app.state.database = database
    monkeypatch.setattr(
        telegram_api,
        "get_settings",
        lambda: Settings(telegram_webhook_secret=SecretStr("webhook-secret")),
    )
    transport = httpx.ASGITransport(app=app)

    try:
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            headers = {"X-Telegram-Bot-Api-Secret-Token": "webhook-secret"}
            first = await client.post(
                "/api/v1/webhooks/telegram", json=PAYLOAD, headers=headers
            )
            duplicate = await client.post(
                "/api/v1/webhooks/telegram", json=PAYLOAD, headers=headers
            )

        assert first.status_code == 202
        assert first.json()["status"] == "stored"
        assert duplicate.status_code == 202
        assert duplicate.json()["status"] == "duplicate"

        async with database.sessions() as session:
            count = await session.scalar(select(func.count()).select_from(Message))
            assert count == 1
    finally:
        app.state.database = None
        await database.close()


@pytest.mark.asyncio
async def test_webhook_rejects_invalid_secret(monkeypatch):
    monkeypatch.setattr(
        telegram_api,
        "get_settings",
        lambda: Settings(telegram_webhook_secret=SecretStr("correct-secret")),
    )
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.post(
            "/api/v1/webhooks/telegram",
            json=PAYLOAD,
            headers={"X-Telegram-Bot-Api-Secret-Token": "wrong-secret"},
        )

    assert response.status_code == 401


@pytest.mark.asyncio
async def test_webhook_returns_retryable_error_when_database_missing(monkeypatch):
    app.state.database = None
    monkeypatch.setattr(
        telegram_api,
        "get_settings",
        lambda: Settings(telegram_webhook_secret=SecretStr("webhook-secret")),
    )
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.post(
            "/api/v1/webhooks/telegram",
            json=PAYLOAD,
            headers={"X-Telegram-Bot-Api-Secret-Token": "webhook-secret"},
        )

    assert response.status_code == 503


@pytest.mark.asyncio
async def test_public_customer_mode_accepts_non_allowlisted_webhook(monkeypatch):
    database = Database("sqlite+aiosqlite:///:memory:")
    await database.initialize()
    app.state.database = database
    app.state.telegram_task_queue = None
    monkeypatch.setattr(
        telegram_api,
        "get_settings",
        lambda: Settings(
            telegram_webhook_secret=SecretStr("webhook-secret"),
            telegram_agent_enabled=True,
            telegram_customer_access_mode="public",
        ),
    )
    payload = {
        **PAYLOAD,
        "update_id": 502,
        "message": {
            **PAYLOAD["message"],
            "from": {"id": 777001, "first_name": "New Customer"},
            "chat": {"id": 777001, "type": "private"},
        },
    }
    transport = httpx.ASGITransport(app=app)
    try:
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            response = await client.post(
                "/api/v1/webhooks/telegram",
                json=payload,
                headers={"X-Telegram-Bot-Api-Secret-Token": "webhook-secret"},
            )
        assert response.status_code == 202
        assert response.json()["status"] == "stored"
        async with database.sessions() as session:
            conversation = await session.scalar(
                select(Message).where(Message.external_message_id == "25")
            )
            assert conversation is not None
    finally:
        app.state.database = None
        app.state.telegram_task_queue = None
        await database.close()

import httpx
import pytest
from pydantic import ValidationError

from app.integrations.telegram import (
    TelegramAPIError,
    TelegramClient,
    TelegramUpdate,
)


def test_telegram_update_parses_private_text_message() -> None:
    update = TelegramUpdate.model_validate(
        {
            "update_id": 123,
            "message": {
                "message_id": 7,
                "date": 1_798_000_000,
                "from": {"id": 42, "is_bot": False, "first_name": "Asha"},
                "chat": {"id": 42, "type": "private"},
                "text": "I need social media marketing",
            },
        }
    )

    assert update.update_id == 123
    assert update.message is not None
    assert update.message.from_user is not None
    assert update.message.from_user.id == 42
    assert update.message.text == "I need social media marketing"


def test_telegram_update_accepts_non_message_update() -> None:
    update = TelegramUpdate.model_validate({"update_id": 124, "callback_query": {}})
    assert update.message is None


def test_telegram_update_requires_update_id() -> None:
    with pytest.raises(ValidationError):
        TelegramUpdate.model_validate({"message": {}})


@pytest.mark.asyncio
async def test_send_message_calls_telegram_api() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(
            200,
            json={"ok": True, "result": {"message_id": 9, "chat": {"id": 42}}},
        )

    client = TelegramClient("test-token", transport=httpx.MockTransport(handler))
    result = await client.send_message(42, "Thanks for reaching out")

    assert result["message_id"] == 9
    assert len(requests) == 1
    assert requests[0].url.path.endswith("/sendMessage")
    assert requests[0].read() == b'{"chat_id":42,"text":"Thanks for reaching out"}'


@pytest.mark.asyncio
async def test_send_message_raises_on_telegram_api_error() -> None:
    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200, json={"ok": False, "description": "bot was blocked by the user"}
        )

    client = TelegramClient("test-token", transport=httpx.MockTransport(handler))
    with pytest.raises(TelegramAPIError, match="blocked"):
        await client.send_message(42, "Hello")


@pytest.mark.asyncio
async def test_send_message_rejects_blank_text() -> None:
    client = TelegramClient("test-token")
    with pytest.raises(ValueError, match="cannot be empty"):
        await client.send_message(42, "  ")


@pytest.mark.asyncio
async def test_set_webhook_subscribes_to_messages_and_callback_queries() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json={"ok": True, "result": True})

    client = TelegramClient("test-token", transport=httpx.MockTransport(handler))
    result = await client.set_webhook(
        "https://cx-bot-staging.onrender.com/api/v1/webhooks/telegram",
        secret_token="staging-webhook-secret",
    )

    assert result is True
    assert requests[0].url.path.endswith("/setWebhook")
    assert requests[0].read() == (
        b'{"url":"https://cx-bot-staging.onrender.com/api/v1/webhooks/telegram",'
        b'"secret_token":"staging-webhook-secret",'
        b'"allowed_updates":["message","callback_query"],'
        b'"drop_pending_updates":false}'
    )


@pytest.mark.asyncio
async def test_set_webhook_rejects_non_https_url() -> None:
    client = TelegramClient("test-token")
    with pytest.raises(ValueError, match="HTTPS"):
        await client.set_webhook("http://example.com/hook", secret_token="secret")

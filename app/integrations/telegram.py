from typing import Any

import httpx
from pydantic import BaseModel, ConfigDict, Field


class TelegramUser(BaseModel):
    id: int
    is_bot: bool = False
    first_name: str = ""
    username: str | None = None


class TelegramChat(BaseModel):
    id: int
    type: str = "private"


class TelegramMessage(BaseModel):
    message_id: int
    date: int
    chat: TelegramChat
    from_user: TelegramUser | None = Field(default=None, alias="from")
    text: str | None = None

    model_config = ConfigDict(populate_by_name=True, extra="ignore")


class TelegramCallbackQuery(BaseModel):
    id: str | None = None
    from_user: TelegramUser | None = Field(default=None, alias="from")
    message: TelegramMessage | None = None
    data: str | None = None

    model_config = ConfigDict(populate_by_name=True, extra="ignore")


class TelegramUpdate(BaseModel):
    update_id: int
    message: TelegramMessage | None = None
    callback_query: TelegramCallbackQuery | None = None

    model_config = ConfigDict(extra="ignore")


class TelegramAPIError(RuntimeError):
    pass


class TelegramClient:
    """Minimal Telegram Bot API client. Keep the bot token server-side."""

    def __init__(
        self,
        token: str,
        *,
        timeout: float = 10.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        if not token.strip():
            raise ValueError("Telegram bot token cannot be empty")
        self._base_url = f"https://api.telegram.org/bot{token}"
        self._timeout = timeout
        self._transport = transport

    async def set_webhook(
        self,
        url: str,
        *,
        secret_token: str,
        allowed_updates: list[str] | None = None,
    ) -> bool:
        """Register the webhook and explicitly subscribe to callback queries."""
        if not url.startswith("https://"):
            raise ValueError("Telegram webhook URL must use HTTPS")
        if not secret_token:
            raise ValueError("Telegram webhook secret cannot be empty")
        payload = {
            "url": url,
            "secret_token": secret_token,
            "allowed_updates": allowed_updates or ["message", "callback_query"],
            "drop_pending_updates": False,
        }
        async with httpx.AsyncClient(
            timeout=self._timeout, transport=self._transport
        ) as client:
            response = await client.post(f"{self._base_url}/setWebhook", json=payload)
            response.raise_for_status()
            result = response.json()
        if not result.get("ok"):
            description = result.get("description", "Unknown Telegram API error")
            raise TelegramAPIError(description)
        return bool(result.get("result"))

    async def answer_callback_query(
        self, callback_query_id: str, *, text: str | None = None, show_alert: bool = False
    ) -> bool:
        payload: dict[str, Any] = {
            "callback_query_id": callback_query_id,
            "show_alert": show_alert,
        }
        if text:
            payload["text"] = text
        async with httpx.AsyncClient(
            timeout=self._timeout, transport=self._transport
        ) as client:
            response = await client.post(
                f"{self._base_url}/answerCallbackQuery", json=payload
            )
            response.raise_for_status()
            result = response.json()
        if not result.get("ok"):
            description = result.get("description", "Unknown Telegram API error")
            raise TelegramAPIError(description)
        return bool(result.get("result"))

    async def delete_message(self, chat_id: int, message_id: int) -> bool:
        async with httpx.AsyncClient(
            timeout=self._timeout, transport=self._transport
        ) as client:
            response = await client.post(
                f"{self._base_url}/deleteMessage",
                json={"chat_id": chat_id, "message_id": message_id},
            )
            response.raise_for_status()
            payload = response.json()
        if not payload.get("ok"):
            description = payload.get("description", "Unknown Telegram API error")
            raise TelegramAPIError(description)
        return bool(payload.get("result"))

    async def send_message(
        self, chat_id: int, text: str, *, reply_markup: dict | None = None
    ) -> dict[str, Any]:
        if not text.strip():
            raise ValueError("Telegram message cannot be empty")
        payload = {"chat_id": chat_id, "text": text}
        if reply_markup is not None:
            payload["reply_markup"] = reply_markup
        async with httpx.AsyncClient(
            timeout=self._timeout, transport=self._transport
        ) as client:
            response = await client.post(
                f"{self._base_url}/sendMessage",
                json=payload,
            )
            response.raise_for_status()
            payload = response.json()
        if not payload.get("ok"):
            description = payload.get("description", "Unknown Telegram API error")
            raise TelegramAPIError(description)
        return payload["result"]

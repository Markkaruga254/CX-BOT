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


class TelegramUpdate(BaseModel):
    update_id: int
    message: TelegramMessage | None = None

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

    async def send_message(self, chat_id: int, text: str) -> dict[str, Any]:
        if not text.strip():
            raise ValueError("Telegram message cannot be empty")
        async with httpx.AsyncClient(
            timeout=self._timeout, transport=self._transport
        ) as client:
            response = await client.post(
                f"{self._base_url}/sendMessage",
                json={"chat_id": chat_id, "text": text},
            )
            response.raise_for_status()
            payload = response.json()
        if not payload.get("ok"):
            description = payload.get("description", "Unknown Telegram API error")
            raise TelegramAPIError(description)
        return payload["result"]

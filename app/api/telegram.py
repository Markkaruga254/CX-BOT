import secrets

from fastapi import APIRouter, Header, HTTPException, Request, status
from pydantic import ValidationError

from app.config import get_settings
from app.integrations.telegram import TelegramUpdate

router = APIRouter(prefix="/webhooks", tags=["telegram"])


@router.post("/telegram", status_code=status.HTTP_202_ACCEPTED)
async def receive_telegram_update(
    request: Request,
    x_telegram_bot_api_secret_token: str | None = Header(default=None),
) -> dict[str, int | str | bool]:
    configured_secret = get_settings().telegram_webhook_secret
    if configured_secret is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Telegram webhook is not configured",
        )

    expected = configured_secret.get_secret_value()
    if not x_telegram_bot_api_secret_token or not secrets.compare_digest(
        x_telegram_bot_api_secret_token, expected
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid webhook token",
        )

    try:
        update = TelegramUpdate.model_validate(await request.json())
    except (ValidationError, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid Telegram update payload",
        ) from exc

    # Message processing waits for durable conversation storage so updates are
    # not silently lost across restarts or multiple Cloud Run instances.
    return {
        "status": "accepted",
        "update_id": update.update_id,
        "has_message": update.message is not None,
    }

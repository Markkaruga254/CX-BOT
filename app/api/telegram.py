import secrets

from fastapi import APIRouter, Header, HTTPException, Request, status
from pydantic import ValidationError

from app.config import get_settings
from app.db.repository import ConversationRepository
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

    database = getattr(request.app.state, "database", None)
    if database is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Conversation storage is not configured",
        )

    try:
        async with database.sessions() as session:
            repository = ConversationRepository(session)
            recorded = await repository.record_telegram_update(update)
            processed = (
                await repository.is_update_processed(str(update.update_id))
                if not recorded
                else False
            )
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Could not persist Telegram update",
        ) from exc

    processor = getattr(request.app.state, "telegram_processor", None)
    message = update.message
    should_process = (
        processor is not None
        and message is not None
        and message.chat.type == "private"
        and message.from_user is not None
        and not message.from_user.is_bot
        and bool(message.text and message.text.strip())
    )
    if should_process and not processed:
        try:
            await processor.process(update)
        except Exception as exc:
            # The receipt remains retryable; Telegram can redeliver the update.
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Could not process Telegram message",
            ) from exc
        return {
            "status": "replied",
            "update_id": update.update_id,
            "has_message": True,
        }

    if not recorded and processed:
        return {
            "status": "duplicate",
            "update_id": update.update_id,
            "has_message": update.message is not None,
        }

    return {
        "status": "stored" if recorded else "duplicate",
        "update_id": update.update_id,
        "has_message": update.message is not None,
    }

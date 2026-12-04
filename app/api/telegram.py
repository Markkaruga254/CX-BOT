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
    settings = get_settings()
    configured_secret = settings.telegram_webhook_secret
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

    message = update.message
    eligible = (
        message is not None
        and message.chat.type == "private"
        and message.from_user is not None
        and not message.from_user.is_bot
        and bool(message.text and message.text.strip())
    )

    database = getattr(request.app.state, "database", None)
    if database is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Conversation storage is not configured",
        )

    # Staging customer traffic is restricted, but provisioned active staff
    # must also be able to reach their Telegram inbox and approval commands.
    if (
        settings.telegram_agent_enabled
        and eligible
        and settings.telegram_customer_access_mode == "allowlist"
        and message.from_user.id != settings.telegram_allowed_user_id
    ):
        async with database.sessions() as session:
            staff = await ConversationRepository(session).get_active_staff(
                message.from_user.id
            )
        if staff is None:
            return {
                "status": "ignored",
                "update_id": update.update_id,
                "has_message": True,
            }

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

    task_queue = getattr(request.app.state, "telegram_task_queue", None)
    if eligible and task_queue is not None and not processed:
        try:
            await task_queue.enqueue_telegram_update(str(update.update_id))
        except Exception as exc:
            # Telegram will redeliver the update; persistence is idempotent and
            # the same deterministic Cloud Task name can safely be enqueued again.
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Could not enqueue Telegram update",
            ) from exc
        return {
            "status": "queued",
            "update_id": update.update_id,
            "has_message": True,
        }

    return {
        "status": "stored" if recorded else "duplicate",
        "update_id": update.update_id,
        "has_message": update.message is not None,
    }

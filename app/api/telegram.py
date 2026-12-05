import logging
import secrets

from fastapi import APIRouter, Header, HTTPException, Request, status
from pydantic import ValidationError

from app.config import get_settings
from app.db.repository import ConversationRepository
from app.integrations.telegram import TelegramUpdate
from app.services.staff_portal_routing import is_staff_portal_request

logger = logging.getLogger(__name__)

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
    if (
        message is None
        and update.callback_query is not None
        and update.callback_query.message is not None
    ):
        message = update.callback_query.message.model_copy(
            update={
                "from_user": update.callback_query.from_user,
                "text": update.callback_query.data,
            }
        )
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

    # Active staff may use the bot even while customer access is allowlisted.
    is_staff_auth_command = bool(
        eligible
        and (
            update.callback_query is not None
            or is_staff_portal_request(message.text or "")
        )
    )
    if (
        settings.telegram_agent_enabled
        and eligible
        and settings.telegram_customer_access_mode == "allowlist"
        and message.from_user.id != settings.telegram_allowed_user_id
        and not is_staff_auth_command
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

    if settings.telegram_agent_enabled and eligible and not processed:
        logger.info(
            "telegram_update_queued update_id=%s newly_recorded=%s",
            update.update_id,
            recorded,
        )
        return {
            "status": "queued" if recorded else "duplicate",
            "update_id": update.update_id,
            "has_message": True,
        }

    return {
        "status": "stored" if recorded else "duplicate",
        "update_id": update.update_id,
        "has_message": update.message is not None,
    }

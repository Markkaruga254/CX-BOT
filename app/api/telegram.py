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

    # Active staff may use the bot even while customer access is allowlisted.
    normalized_text = (message.text or "").strip().lower() if eligible else ""
    staff_commands = {"/dashboard", "/customers", "/customer-inbox", "/conversation", "/assign-conversation", "/inbox", "/approve", "/reject", "/leads", "/lead", "/pipeline", "/followups", "/knowledge", "/propose-knowledge", "/verify-knowledge", "/archive-knowledge", "/propose-followup", "/propose-opportunity", "/assign-lead"}
    command_name = normalized_text.split(maxsplit=1)[0].split("@", maxsplit=1)[0]
    is_staff_auth_command = bool(
        eligible
        and (
            normalized_text.startswith("/staff")
            or command_name in staff_commands
            or normalized_text in {"/admin", "/portal"}
            or "admin portal" in normalized_text
            or "staff portal" in normalized_text
            or "staff dashboard" in normalized_text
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

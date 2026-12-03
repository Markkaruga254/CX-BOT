import asyncio
from typing import Annotated

from fastapi import APIRouter, Header, HTTPException, Request, status
from google.auth.transport.requests import Request as GoogleAuthRequest
from google.oauth2 import id_token
from pydantic import BaseModel, Field

from app.agent.telegram_processor import UpdateAlreadyProcessing
from app.config import get_settings

router = APIRouter(tags=["internal-tasks"])


class TelegramTaskRequest(BaseModel):
    update_id: str = Field(pattern=r"^\d{1,64}$")


def verify_cloud_tasks_oidc_token(
    token: str,
    *,
    audience: str,
    service_account_email: str,
) -> None:
    claims = id_token.verify_oauth2_token(
        token,
        GoogleAuthRequest(),
        audience=audience,
    )
    if (
        claims.get("email") != service_account_email
        or claims.get("email_verified") is not True
    ):
        raise ValueError("OIDC token was not issued for the configured task service account")


@router.post("/internal/tasks/telegram", status_code=status.HTTP_200_OK)
async def process_telegram_task(
    payload: TelegramTaskRequest,
    request: Request,
    authorization: Annotated[str | None, Header()] = None,
) -> dict[str, str]:
    settings = get_settings()
    if not settings.telegram_task_service_account_email or not settings.telegram_task_oidc_audience:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Cloud Tasks worker authentication is not configured",
        )
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing Cloud Tasks identity token",
        )

    try:
        await asyncio.to_thread(
            verify_cloud_tasks_oidc_token,
            authorization.removeprefix("Bearer ").strip(),
            audience=settings.telegram_task_oidc_audience,
            service_account_email=settings.telegram_task_service_account_email,
        )
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid Cloud Tasks identity token",
        ) from exc

    processor = getattr(request.app.state, "telegram_processor", None)
    if processor is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Telegram agent processor is not configured",
        )

    try:
        await processor.process_update(payload.update_id)
    except UpdateAlreadyProcessing as exc:
        # Ask Cloud Tasks to retry rather than acknowledging work held by another
        # worker. The database lease allows a retry to reclaim abandoned work.
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Telegram update is already being processed",
        ) from exc
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Telegram update processing failed",
        ) from exc

    return {"status": "processed", "update_id": payload.update_id}

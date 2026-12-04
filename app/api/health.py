import logging

from fastapi import APIRouter, HTTPException, Request, status
from sqlalchemy import text

from app.config import get_settings

logger = logging.getLogger(__name__)
router = APIRouter(tags=["health"])


@router.get("/", include_in_schema=False)
async def service_info() -> dict[str, str]:
    """Small landing response so the service URL is visibly online."""
    return {
        "service": "CX-BOT",
        "status": "online",
        "health": "/health",
        "readiness": "/ready",
    }


@router.get("/health", include_in_schema=False)
async def health() -> dict[str, str]:
    """Liveness probe: the ASGI process is responding."""
    return {"status": "ok"}


@router.get("/ready", include_in_schema=False)
async def ready(request: Request) -> dict[str, object]:
    """Readiness probe for the public Telegram agent runtime.

    This checks the dependencies required to accept and process webhook updates.
    It deliberately does not call Gemini: provider availability is external and
    a probe must not consume model quota or make readiness depend on transient
    upstream rate limits.
    """
    settings = get_settings()
    if not settings.telegram_agent_enabled:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Telegram agent is disabled",
        )

    database = getattr(request.app.state, "database", None)
    processor = getattr(request.app.state, "telegram_processor", None)
    worker_task = getattr(request.app.state, "telegram_worker_task", None)

    if database is None or processor is None or worker_task is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Telegram agent runtime is not fully initialized",
        )

    if worker_task.done():
        logger.error("Telegram worker task is not running")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Telegram worker is not running",
        )

    try:
        async with database.engine.connect() as connection:
            await connection.execute(text("SELECT 1"))
    except Exception as exc:
        logger.exception("Readiness database check failed")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Conversation database is unavailable",
        ) from exc

    return {
        "status": "ready",
        "checks": {
            "database": "ok",
            "telegram_processor": "initialized",
            "telegram_worker": "running",
            "gemini": "configured",
        },
    }

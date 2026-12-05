import asyncio
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.agent.provider import GeminiQualificationProvider
from app.agent.service import LeadQualificationAgent
from app.agent.telegram_processor import TelegramConversationProcessor
from app.api.agent import router as agent_router
from app.api.health import router as health_router
from app.api.telegram import router as telegram_router
from app.config import get_settings
from app.db.database import Database
from app.integrations.supabase_auth import SupabaseAuthClient
from app.integrations.telegram import TelegramClient
from app.services.staff_authentication import StaffAuthenticationService
from app.services.telegram_worker import run_telegram_worker


@asynccontextmanager
async def lifespan(application: FastAPI):
    settings = get_settings()
    database = None
    worker_task = None
    application.state.telegram_processor = None
    application.state.telegram_worker_task = None
    application.state.database = None

    try:
        if settings.database_url is not None:
            database = Database(settings.database_url.get_secret_value())
            await database.initialize()
        application.state.database = database

        if settings.telegram_agent_enabled:
            if (
                settings.app_env.lower() in {"production", "prod"}
                and not settings.telegram_production_rollout_approved
            ):
                raise RuntimeError(
                    "Telegram agent activation in production requires "
                    "TELEGRAM_PRODUCTION_ROLLOUT_APPROVED=true"
                )

            required = {
                "DATABASE_URL": database,
                "TELEGRAM_BOT_TOKEN": settings.telegram_bot_token,
                "TELEGRAM_WEBHOOK_SECRET": settings.telegram_webhook_secret,
                "GEMINI_API_KEY": settings.gemini_api_key,
            }
            missing = [name for name, value in required.items() if not value]
            if (
                settings.telegram_customer_access_mode == "allowlist"
                and settings.telegram_allowed_user_id is None
            ):
                missing.append("TELEGRAM_ALLOWED_USER_ID")
            if missing:
                raise RuntimeError(
                    "TELEGRAM_AGENT_ENABLED requires: " + ", ".join(missing)
                )

            agent = LeadQualificationAgent(
                provider=GeminiQualificationProvider(settings)
            )
            demo_password_auth = settings.staff_demo_password_auth_enabled
            if demo_password_auth and settings.app_env.lower() != "staging":
                raise RuntimeError(
                    "STAFF_DEMO_PASSWORD_AUTH_ENABLED is permitted only when APP_ENV=staging"
                )
            auth_client = None
            if settings.supabase_url and settings.supabase_anon_key:
                auth_client = SupabaseAuthClient(
                    project_url=settings.supabase_url,
                    anon_key=settings.supabase_anon_key.get_secret_value(),
                )
            staff_authentication = None
            if auth_client is not None or demo_password_auth:
                staff_authentication = StaffAuthenticationService(
                    database=database,
                    auth=auth_client,
                    demo_password_auth=demo_password_auth,
                )
            application.state.telegram_processor = TelegramConversationProcessor(
                database=database,
                agent=agent,
                telegram=TelegramClient(
                    settings.telegram_bot_token.get_secret_value()
                ),
                allowed_user_id=settings.telegram_allowed_user_id,
                customer_access_mode=settings.telegram_customer_access_mode,
                staff_authentication=staff_authentication,
            )
            worker_task = asyncio.create_task(
                run_telegram_worker(
                    database=database,
                    processor=application.state.telegram_processor,
                ),
                name="cxbot-telegram-worker",
            )
            application.state.telegram_worker_task = worker_task

        yield
    finally:
        if worker_task is not None:
            worker_task.cancel()
            await asyncio.gather(worker_task, return_exceptions=True)
        if database is not None:
            await database.close()


settings = get_settings()
app = FastAPI(title=settings.app_name, version="0.9.0", lifespan=lifespan)
app.include_router(health_router)
app.include_router(agent_router, prefix=settings.api_prefix)
app.include_router(telegram_router, prefix=settings.api_prefix)

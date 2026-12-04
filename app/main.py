from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.agent.provider import VertexQualificationProvider
from app.agent.service import LeadQualificationAgent
from app.agent.telegram_processor import TelegramConversationProcessor
from app.api.agent import router as agent_router
from app.api.health import router as health_router
from app.api.tasks import router as tasks_router
from app.api.telegram import router as telegram_router
from app.config import get_settings
from app.db.database import Database
from app.integrations.cloud_tasks import CloudTasksQueue
from app.integrations.erpnext import ERPNextClient
from app.integrations.erpnext_crm import ERPNextCRM
from app.integrations.telegram import TelegramClient


@asynccontextmanager
async def lifespan(application: FastAPI):
    settings = get_settings()
    database = None
    application.state.telegram_processor = None
    application.state.telegram_task_queue = None
    application.state.database = None

    try:
        if settings.database_url is not None:
            database = Database(settings.database_url.get_secret_value())
            await database.initialize()
        application.state.database = database

        if settings.telegram_agent_enabled:
            if settings.app_env.lower() in {"production", "prod"}:
                raise RuntimeError(
                    "Telegram agent activation in production requires a separate "
                    "production rollout approval"
                )

            required = {
                "DATABASE_URL": database,
                "TELEGRAM_BOT_TOKEN": settings.telegram_bot_token,
                "TELEGRAM_WEBHOOK_SECRET": settings.telegram_webhook_secret,
                "TELEGRAM_ALLOWED_USER_ID": settings.telegram_allowed_user_id,
                "GOOGLE_CLOUD_PROJECT": settings.google_cloud_project,
                "VERTEX_AI_MODEL": settings.vertex_ai_model,
                "CLOUD_TASKS_LOCATION": settings.cloud_tasks_location,
                "CLOUD_TASKS_QUEUE": settings.cloud_tasks_queue,
                "TELEGRAM_TASK_TARGET_URL": settings.telegram_task_target_url,
                "TELEGRAM_TASK_SERVICE_ACCOUNT_EMAIL": (
                    settings.telegram_task_service_account_email
                ),
                "TELEGRAM_TASK_OIDC_AUDIENCE": settings.telegram_task_oidc_audience,
                "ERPNEXT_BASE_URL": settings.erpnext_base_url,
                "ERPNEXT_API_KEY": settings.erpnext_api_key,
                "ERPNEXT_API_SECRET": settings.erpnext_api_secret,
            }
            missing = [name for name, value in required.items() if not value]
            if missing:
                raise RuntimeError(
                    "TELEGRAM_AGENT_ENABLED requires: " + ", ".join(missing)
                )

            application.state.telegram_task_queue = CloudTasksQueue(
                project=settings.google_cloud_project,
                location=settings.cloud_tasks_location,
                queue=settings.cloud_tasks_queue,
                target_url=settings.telegram_task_target_url,
                service_account_email=settings.telegram_task_service_account_email,
                audience=settings.telegram_task_oidc_audience,
            )
            erpnext = ERPNextClient(
                base_url=settings.erpnext_base_url,
                api_key=settings.erpnext_api_key.get_secret_value(),
                api_secret=settings.erpnext_api_secret.get_secret_value(),
            )
            agent = LeadQualificationAgent(
                provider=VertexQualificationProvider(settings),
                crm=ERPNextCRM(erpnext, company=settings.erpnext_company),
            )
            application.state.telegram_processor = TelegramConversationProcessor(
                database=database,
                agent=agent,
                telegram=TelegramClient(settings.telegram_bot_token.get_secret_value()),
                allowed_user_id=settings.telegram_allowed_user_id,
            )

        yield
    finally:
        if database is not None:
            await database.close()


settings = get_settings()
app = FastAPI(title=settings.app_name, version="0.7.0", lifespan=lifespan)
app.include_router(health_router)
app.include_router(agent_router, prefix=settings.api_prefix)
app.include_router(telegram_router, prefix=settings.api_prefix)
app.include_router(tasks_router)

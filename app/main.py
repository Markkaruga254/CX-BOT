from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.agent.crm import MockCRM
from app.agent.provider import VertexQualificationProvider
from app.agent.service import LeadQualificationAgent
from app.agent.telegram_processor import TelegramConversationProcessor
from app.api.agent import router as agent_router
from app.api.health import router as health_router
from app.api.telegram import router as telegram_router
from app.config import get_settings
from app.db.database import Database
from app.integrations.telegram import TelegramClient


@asynccontextmanager
async def lifespan(application: FastAPI):
    settings = get_settings()
    database = None
    application.state.telegram_processor = None
    application.state.database = None

    try:
        if settings.database_url is not None:
            database = Database(settings.database_url.get_secret_value())
            await database.initialize()
        application.state.database = database

        if settings.telegram_agent_enabled:
            if settings.app_env.lower() == "production":
                raise RuntimeError(
                    "Telegram agent is disabled in production until the ERPNext-backed "
                    "CRM adapter and durable task worker are configured"
                )
            if (
                database is None
                or settings.telegram_bot_token is None
                or not settings.google_cloud_project
                or not settings.vertex_ai_model
            ):
                raise RuntimeError(
                    "TELEGRAM_AGENT_ENABLED requires DATABASE_URL, TELEGRAM_BOT_TOKEN, "
                    "GOOGLE_CLOUD_PROJECT, and VERTEX_AI_MODEL"
                )

            agent = LeadQualificationAgent(
                provider=VertexQualificationProvider(settings),
                crm=MockCRM(),
            )
            application.state.telegram_processor = TelegramConversationProcessor(
                database=database,
                agent=agent,
                telegram=TelegramClient(settings.telegram_bot_token.get_secret_value()),
            )

        yield
    finally:
        if database is not None:
            await database.close()


settings = get_settings()
app = FastAPI(title=settings.app_name, version="0.5.0", lifespan=lifespan)
app.include_router(health_router)
app.include_router(agent_router, prefix=settings.api_prefix)
app.include_router(telegram_router, prefix=settings.api_prefix)

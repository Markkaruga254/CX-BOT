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
    if settings.database_url is not None:
        database = Database(settings.database_url.get_secret_value())
        await database.initialize()
    application.state.database = database

    # MockCRM is intentionally limited to non-production development. Production
    # orchestration will be enabled when the ERPNext adapter is configured.
    if (
        database is not None
        and settings.app_env != "production"
        and settings.telegram_bot_token is not None
        and settings.google_cloud_project
        and settings.vertex_ai_model
    ):
        agent = LeadQualificationAgent(
            provider=VertexQualificationProvider(settings),
            crm=MockCRM(),
        )
        application.state.telegram_processor = TelegramConversationProcessor(
            database=database,
            agent=agent,
            telegram=TelegramClient(settings.telegram_bot_token.get_secret_value()),
        )

    try:
        yield
    finally:
        if database is not None:
            await database.close()


settings = get_settings()
app = FastAPI(title=settings.app_name, version="0.4.0", lifespan=lifespan)
app.include_router(health_router)
app.include_router(agent_router, prefix=settings.api_prefix)
app.include_router(telegram_router, prefix=settings.api_prefix)

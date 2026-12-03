from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api.agent import router as agent_router
from app.api.health import router as health_router
from app.api.telegram import router as telegram_router
from app.config import get_settings
from app.db.database import Database


@asynccontextmanager
async def lifespan(application: FastAPI):
    settings = get_settings()
    database = None
    if settings.database_url is not None:
        database = Database(settings.database_url.get_secret_value())
        await database.initialize()
    application.state.database = database
    try:
        yield
    finally:
        if database is not None:
            await database.close()


settings = get_settings()
app = FastAPI(title=settings.app_name, version="0.3.0", lifespan=lifespan)
app.include_router(health_router)
app.include_router(agent_router, prefix=settings.api_prefix)
app.include_router(telegram_router, prefix=settings.api_prefix)

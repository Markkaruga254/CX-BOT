from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api.agent import router as agent_router
from app.api.health import router as health_router
from app.api.telegram import router as telegram_router
from app.config import get_settings


@asynccontextmanager
async def lifespan(_: FastAPI):
    # External clients and database pools will be initialized here as integrations land.
    yield


settings = get_settings()
app = FastAPI(title=settings.app_name, version="0.2.0", lifespan=lifespan)
app.include_router(health_router)
app.include_router(agent_router, prefix=settings.api_prefix)
app.include_router(telegram_router, prefix=settings.api_prefix)

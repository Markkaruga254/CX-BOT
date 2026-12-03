from functools import lru_cache

from app.agent.crm import MockCRM
from app.agent.model import build_qualification_model
from app.agent.service import QualificationAgent
from app.config import get_settings


@lru_cache
def get_mock_crm() -> MockCRM:
    return MockCRM()


@lru_cache
def get_qualification_agent() -> QualificationAgent:
    settings = get_settings()
    if settings.app_env.lower() in {"production", "prod"}:
        raise RuntimeError("MockCRM is disabled in production until ERPNext is connected")
    return QualificationAgent(
        model=build_qualification_model(settings),
        crm=get_mock_crm(),
    )

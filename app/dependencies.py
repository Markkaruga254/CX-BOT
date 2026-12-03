from functools import lru_cache

from fastapi import HTTPException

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
        raise HTTPException(
            status_code=503,
            detail="Production CRM integration is not configured",
        )
    try:
        model = build_qualification_model(settings)
    except RuntimeError as exc:
        raise HTTPException(
            status_code=503,
            detail="Vertex AI qualification is not configured",
        ) from exc
    return QualificationAgent(model=model, crm=get_mock_crm())

import secrets

from fastapi import APIRouter, Header, HTTPException

from app.agent.crm import MockCRM
from app.agent.provider import VertexQualificationProvider
from app.agent.schemas import QualificationRequest, QualificationResponse
from app.agent.service import LeadQualificationAgent
from app.config import get_settings

router = APIRouter(prefix="/agent", tags=["agent"])
_mock_crm = MockCRM()


@router.post("/qualify", response_model=QualificationResponse)
async def qualify_lead(
    request: QualificationRequest,
    x_agent_api_key: str | None = Header(default=None),
) -> QualificationResponse:
    """Protected development endpoint; uses an in-memory CRM test double only."""
    settings = get_settings()
    if settings.agent_api_key is None:
        raise HTTPException(status_code=503, detail="Agent API is not configured")
    expected = settings.agent_api_key.get_secret_value()
    if not x_agent_api_key or not secrets.compare_digest(x_agent_api_key, expected):
        raise HTTPException(status_code=401, detail="Invalid agent API key")
    try:
        provider = VertexQualificationProvider(settings)
        agent = LeadQualificationAgent(provider=provider, crm=_mock_crm)
        return await agent.handle(request)
    except ValueError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail="Lead qualification failed") from exc

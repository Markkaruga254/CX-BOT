from fastapi import APIRouter, HTTPException

from app.agent.crm import MockCRM
from app.agent.provider import VertexQualificationProvider
from app.agent.schemas import QualificationRequest, QualificationResponse
from app.agent.service import LeadQualificationAgent
from app.config import get_settings

router = APIRouter(prefix="/agent", tags=["agent"])
_mock_crm = MockCRM()


@router.post("/qualify", response_model=QualificationResponse)
async def qualify_lead(request: QualificationRequest) -> QualificationResponse:
    """Development endpoint for testing the Gemini qualification loop.

    This endpoint is intentionally not wired to a production CRM or Telegram webhook.
    Protect it with application authentication before exposing it publicly.
    """
    try:
        provider = VertexQualificationProvider(get_settings())
    except ValueError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    agent = LeadQualificationAgent(provider=provider, crm=_mock_crm)
    try:
        return await agent.handle(request)
    except Exception as exc:
        raise HTTPException(status_code=502, detail="Lead qualification failed") from exc

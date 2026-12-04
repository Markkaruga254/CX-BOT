from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status

from app.agent.schemas import QualificationRequest, QualificationResponse
from app.agent.service import QualificationAgent
from app.dependencies import get_qualification_agent

router = APIRouter(prefix="/agent", tags=["agent"])


@router.post("/qualify", response_model=QualificationResponse, status_code=status.HTTP_200_OK)
async def qualify_customer(
    request: QualificationRequest,
    agent: Annotated[QualificationAgent, Depends(get_qualification_agent)],
) -> QualificationResponse:
    try:
        return await agent.handle(request)
    except RuntimeError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="The qualification agent is not configured",
        ) from exc

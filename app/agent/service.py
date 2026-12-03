from app.agent.crm import CRMPort
from app.agent.provider import QualificationProvider
from app.agent.schemas import (
    QualificationRequest,
    QualificationResponse,
    QualificationState,
)


class LeadQualificationAgent:
    def __init__(self, provider: QualificationProvider, crm: CRMPort) -> None:
        self._provider = provider
        self._crm = crm

    async def handle(self, request: QualificationRequest) -> QualificationResponse:
        extracted = await self._provider.extract(
            message=request.message,
            previous_state=request.previous_state,
        )
        # Omit schema defaults as well as nulls so absent facts cannot erase prior facts.
        merged = (
            request.previous_state.model_dump(exclude_none=True)
            if request.previous_state
            else {}
        )
        merged.update(extracted.model_dump(exclude_none=True, exclude_defaults=True))
        state = QualificationState.model_validate(merged)

        lead_id = None
        if state.status == "qualified":
            lead_id = await self._crm.create_lead(
                conversation_id=request.conversation_id,
                qualification=state,
            )
            reply = (
                "Thanks — I have enough information to pass your request to our team. "
                "A team member will follow up with you."
            )
        elif state.missing_fields:
            field = state.missing_fields[0]
            questions = {
                "service_interest": "What service are you interested in?",
                "contact_name or contact_phone": (
                    "What name or phone number should our team use to reach you?"
                ),
                "timeline": "When are you hoping to get started?",
            }
            reply = questions[field]
        else:
            reply = "Thanks for sharing that. How can our team help?"

        return QualificationResponse(
            conversation_id=request.conversation_id,
            reply=reply,
            qualification=state,
            lead_id=lead_id,
        )

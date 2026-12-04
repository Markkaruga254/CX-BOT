from app.agent.crm import CRMPort
from app.agent.provider import QualificationProvider
from app.agent.schemas import (
    AgentTurn,
    QualificationRequest,
    QualificationResponse,
    QualificationState,
)


class LeadQualificationAgent:
    def __init__(self, provider: QualificationProvider, crm: CRMPort) -> None:
        self._provider = provider
        self._crm = crm

    async def handle(self, request: QualificationRequest) -> QualificationResponse:
        command = request.message.strip().split(maxsplit=1)[0].lower()
        if command in {"/start", "/help"}:
            reply = (
                "Hello! I'm the agency's customer assistant. I can help you understand "
                "our services, discuss what you're looking to achieve, and connect you "
                "with the right team member. What would you like help with?"
            )
            state = QualificationState.model_validate(
                request.previous_state.model_dump(exclude_none=True)
                if request.previous_state
                else {}
            )
            return QualificationResponse(
                conversation_id=request.conversation_id,
                reply=reply,
                qualification=state,
            )

        respond = getattr(self._provider, "respond", None)
        if respond is not None:
            turn: AgentTurn = await respond(
                message=request.message,
                previous_state=request.previous_state,
                history=request.history,
            )
            extracted = turn.extraction
            reply = turn.reply
        else:
            extracted = await self._provider.extract(
                message=request.message,
                previous_state=request.previous_state,
            )
            reply = ""

        merged = (
            request.previous_state.model_dump(exclude_none=True)
            if request.previous_state
            else {}
        )
        merged.update(extracted.model_dump(exclude_none=True, exclude_defaults=True))
        state = QualificationState.model_validate(merged)

        if respond is None:
            questions = {
                "service_interest": "What service are you interested in?",
                "contact_name or contact_phone": (
                    "What name or phone number should our team use to reach you?"
                ),
                "timeline": "When are you hoping to get started?",
            }
            reply = (
                questions[state.missing_fields[0]]
                if state.missing_fields
                else "Thanks for sharing that. How can our team help?"
            )

        lead_id = None
        if state.status == "qualified":
            lead_id = await self._crm.create_lead(
                conversation_id=request.conversation_id,
                qualification=state,
            )
            if respond is not None:
                reply = (
                    f"{reply.rstrip()}\n\nI've recorded your enquiry for our team. "
                    "A team member can now follow up with you."
                )
            else:
                reply = (
                    "Thanks — I have enough information to pass your request to our team. "
                    "A team member will follow up with you."
                )

        return QualificationResponse(
            conversation_id=request.conversation_id,
            reply=reply,
            qualification=state,
            lead_id=lead_id,
        )

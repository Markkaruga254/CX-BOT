from app.agent.crm import CRMPort
from app.agent.model import QualificationModel
from app.agent.schemas import (
    QualificationFields,
    QualificationRequest,
    QualificationResponse,
    QualifiedLead,
)

REQUIRED_FIELDS = (
    "full_name",
    "business_name",
    "service_interest",
    "budget_range",
    "timeline",
)


class QualificationAgent:
    def __init__(self, model: QualificationModel, crm: CRMPort) -> None:
        self._model = model
        self._crm = crm

    async def handle(self, request: QualificationRequest) -> QualificationResponse:
        known = request.known_fields.model_dump()
        assessment = await self._model.assess(message=request.message, known_fields=known)
        extracted = assessment.extracted.model_dump()
        merged = {
            key: extracted[key] if extracted[key] else known[key]
            for key in QualificationFields.model_fields
        }
        fields = QualificationFields.model_validate(merged)
        missing = [field for field in REQUIRED_FIELDS if not getattr(fields, field)]
        qualified = not missing
        crm_lead_id: str | None = None

        if qualified:
            lead = await self._crm.create_or_update_qualified_lead(
                QualifiedLead(
                    conversation_id=request.conversation_id,
                    customer_id=request.customer_id,
                    campaign_id=request.campaign_id,
                    fields=fields,
                )
            )
            crm_lead_id = lead["name"]

        return QualificationResponse(
            reply=assessment.reply,
            fields=fields,
            missing_fields=missing,
            qualified=qualified,
            confidence=assessment.confidence,
            handoff_required=assessment.handoff_required,
            handoff_reason=assessment.handoff_reason,
            crm_lead_id=crm_lead_id,
        )

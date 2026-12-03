from pydantic import BaseModel, ConfigDict, Field


class QualificationFields(BaseModel):
    model_config = ConfigDict(extra="forbid")
    full_name: str | None = Field(default=None, max_length=120)
    business_name: str | None = Field(default=None, max_length=160)
    service_interest: str | None = Field(default=None, max_length=240)
    budget_range: str | None = Field(default=None, max_length=120)
    timeline: str | None = Field(default=None, max_length=120)


class QualificationAssessment(BaseModel):
    model_config = ConfigDict(extra="forbid")
    extracted: QualificationFields
    reply: str = Field(min_length=1, max_length=1200)
    confidence: float = Field(ge=0, le=1)
    handoff_required: bool = False
    handoff_reason: str | None = Field(default=None, max_length=300)


class QualificationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    conversation_id: str = Field(min_length=1, max_length=128)
    customer_id: str = Field(min_length=1, max_length=128)
    message: str = Field(min_length=1, max_length=4000)
    campaign_id: str | None = Field(default=None, max_length=128)
    known_fields: QualificationFields = Field(default_factory=QualificationFields)


class QualifiedLead(BaseModel):
    conversation_id: str
    customer_id: str
    campaign_id: str | None = None
    fields: QualificationFields


class QualificationResponse(BaseModel):
    reply: str
    fields: QualificationFields
    missing_fields: list[str]
    qualified: bool
    confidence: float
    handoff_required: bool
    handoff_reason: str | None = None
    crm_lead_id: str | None = None

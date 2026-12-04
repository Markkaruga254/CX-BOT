from typing import Literal

from pydantic import BaseModel, Field, model_validator


class QualificationExtraction(BaseModel):
    """Structured facts extracted from one customer message and its context."""

    contact_name: str | None = None
    business_name: str | None = None
    contact_phone: str | None = None
    contact_email: str | None = None
    service_interest: str | None = None
    budget_range: str | None = None
    timeline: str | None = None
    location: str | None = None
    intent: Literal["buying", "researching", "support", "other"] = "other"
    summary: str = Field(default="", max_length=500)
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)


class AgentTurn(BaseModel):
    """One customer-facing answer plus the facts extracted from that turn."""

    reply: str = Field(min_length=1, max_length=1500)
    extraction: QualificationExtraction


class ConversationMessage(BaseModel):
    role: Literal["customer", "assistant"]
    text: str = Field(max_length=4000)


class QualificationState(QualificationExtraction):
    status: Literal["new", "in_progress", "qualified"] = "new"
    missing_fields: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def derive_status(self) -> "QualificationState":
        required = {
            "service_interest": self.service_interest,
            "contact_name or contact_phone": self.contact_name or self.contact_phone,
            "timeline": self.timeline,
        }
        self.missing_fields = [name for name, value in required.items() if not value]
        if not self.missing_fields and self.intent == "buying":
            self.status = "qualified"
        elif any(value for value in required.values()):
            self.status = "in_progress"
        else:
            self.status = "new"
        return self


class QualificationRequest(BaseModel):
    conversation_id: str = Field(min_length=1, max_length=128)
    message: str = Field(min_length=1, max_length=4000)
    previous_state: QualificationExtraction | None = None
    history: list[ConversationMessage] = Field(default_factory=list)


class QualificationResponse(BaseModel):
    conversation_id: str
    reply: str
    qualification: QualificationState
    lead_id: str | None = None

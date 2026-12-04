from typing import Protocol
from uuid import uuid4

from app.agent.schemas import QualifiedLead


class CRMPort(Protocol):
    async def create_or_update_qualified_lead(
        self, lead: QualifiedLead
    ) -> dict[str, str | None]: ...


class MockCRM:
    """In-memory CRM test double. Never use this adapter in production."""

    def __init__(self) -> None:
        self.leads_by_conversation: dict[str, dict[str, str | None]] = {}

    async def create_or_update_qualified_lead(self, lead: QualifiedLead) -> dict[str, str | None]:
        existing = self.leads_by_conversation.get(lead.conversation_id)
        record: dict[str, str | None] = {
            "name": existing["name"] if existing else f"MOCK-LEAD-{uuid4().hex[:10].upper()}",
            "conversation_id": lead.conversation_id,
            "customer_id": lead.customer_id,
            "campaign_id": lead.campaign_id,
            "full_name": lead.fields.full_name,
            "business_name": lead.fields.business_name,
            "service_interest": lead.fields.service_interest,
            "budget_range": lead.fields.budget_range,
            "timeline": lead.fields.timeline,
        }
        self.leads_by_conversation[lead.conversation_id] = record
        return record

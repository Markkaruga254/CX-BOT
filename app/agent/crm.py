from typing import Protocol

from app.agent.schemas import QualificationState


class CRMPort(Protocol):
    async def create_lead(
        self, *, conversation_id: str, qualification: QualificationState
    ) -> str: ...


class MockCRM:
    """In-memory CRM test double. Never used as the production system of record."""

    def __init__(self) -> None:
        self.leads: dict[str, dict] = {}
        self._conversation_leads: dict[str, str] = {}

    async def create_lead(
        self, *, conversation_id: str, qualification: QualificationState
    ) -> str:
        existing = self._conversation_leads.get(conversation_id)
        if existing:
            return existing
        lead_id = f"mock-lead-{len(self.leads) + 1}"
        self.leads[lead_id] = qualification.model_dump()
        self._conversation_leads[conversation_id] = lead_id
        return lead_id

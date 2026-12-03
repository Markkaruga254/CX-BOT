import pytest

from app.agent.crm import MockCRM
from app.agent.schemas import QualificationExtraction, QualificationRequest
from app.agent.service import LeadQualificationAgent


class FakeProvider:
    def __init__(self, result: QualificationExtraction) -> None:
        self.result = result

    async def extract(self, *, message, previous_state):
        return self.result


@pytest.mark.asyncio
async def test_agent_asks_for_first_missing_field() -> None:
    agent = LeadQualificationAgent(
        provider=FakeProvider(
            QualificationExtraction(service_interest="social media marketing", intent="buying")
        ),
        crm=MockCRM(),
    )
    result = await agent.handle(
        QualificationRequest(conversation_id="conv-1", message="I need social media marketing")
    )
    assert result.reply == "What name or phone number should our team use to reach you?"
    assert result.qualification.status == "in_progress"
    assert result.lead_id is None


@pytest.mark.asyncio
async def test_qualified_lead_is_created_idempotently() -> None:
    crm = MockCRM()
    agent = LeadQualificationAgent(
        provider=FakeProvider(
            QualificationExtraction(
                contact_name="Amina",
                service_interest="SEO",
                timeline="this month",
                intent="buying",
                confidence=0.95,
            )
        ),
        crm=crm,
    )
    request = QualificationRequest(conversation_id="conv-2", message="I need SEO this month")
    first = await agent.handle(request)
    second = await agent.handle(request)
    assert first.qualification.status == "qualified"
    assert first.lead_id == second.lead_id == "mock-lead-1"
    assert len(crm.leads) == 1


def test_previous_facts_are_not_lost_when_new_extraction_is_partial() -> None:
    previous = QualificationExtraction(
        contact_name="Amina", service_interest="SEO", timeline="this month", intent="buying"
    )
    current = QualificationExtraction(summary="Customer confirmed interest")
    merged = previous.model_dump(exclude_none=True)
    merged.update(current.model_dump(exclude_none=True))
    assert QualificationExtraction.model_validate(merged).service_interest == "SEO"

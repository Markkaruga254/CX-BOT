import pytest

from app.agent.crm import MockCRM
from app.agent.schemas import QualificationAssessment, QualificationFields, QualificationRequest
from app.agent.service import QualificationAgent


class FakeQualificationModel:
    def __init__(self, extracted: QualificationFields) -> None:
        self.extracted = extracted

    async def assess(self, *, message: str, known_fields: dict[str, str | None]):
        return QualificationAssessment(
            extracted=self.extracted,
            reply="Thanks. What is your expected timeline?",
            confidence=0.91,
        )


@pytest.mark.asyncio
async def test_agent_asks_for_missing_details_without_creating_lead() -> None:
    crm = MockCRM()
    agent = QualificationAgent(
        model=FakeQualificationModel(
            QualificationFields(full_name="Amina", business_name="Coast Cafe")
        ),
        crm=crm,
    )
    result = await agent.handle(
        QualificationRequest(
            conversation_id="conv-1",
            customer_id="tg-100",
            message="I'm Amina and I run Coast Cafe.",
        )
    )
    assert result.qualified is False
    assert "service_interest" in result.missing_fields
    assert result.crm_lead_id is None
    assert crm.leads_by_conversation == {}


@pytest.mark.asyncio
async def test_agent_creates_one_idempotent_mock_lead_when_qualified() -> None:
    crm = MockCRM()
    fields = QualificationFields(
        full_name="Amina",
        business_name="Coast Cafe",
        service_interest="Social media marketing",
        budget_range="KES 20,000-30,000 per month",
        timeline="This month",
    )
    agent = QualificationAgent(model=FakeQualificationModel(fields), crm=crm)
    request = QualificationRequest(
        conversation_id="conv-2",
        customer_id="tg-200",
        campaign_id="campaign-nov",
        message="I need social media marketing this month, budget 20-30k.",
    )
    first = await agent.handle(request)
    second = await agent.handle(request)
    assert first.qualified is True
    assert first.crm_lead_id == second.crm_lead_id
    assert len(crm.leads_by_conversation) == 1
    assert crm.leads_by_conversation["conv-2"]["campaign_id"] == "campaign-nov"

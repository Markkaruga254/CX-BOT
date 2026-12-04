from datetime import date, timedelta
from decimal import Decimal

import pytest

from app.agent.schemas import QualificationState
from app.integrations.erpnext_crm import CRMValidationError, ERPNextCRM


class FakeERPNextClient:
    def __init__(self, matches=None):
        self.matches = matches or []
        self.created = []

    async def list_docs(self, doctype, **kwargs):
        assert doctype == "Lead"
        return self.matches

    async def create_doc(self, doctype, values):
        self.created.append((doctype, values))
        return {"name": f"{doctype.upper()}-0001"}


@pytest.mark.asyncio
async def test_qualified_lead_reuses_existing_lead_with_same_phone():
    client = FakeERPNextClient(matches=[{"name": "CRM-LEAD-0007"}])
    crm = ERPNextCRM(client)
    qualification = QualificationState(
        contact_name="Amina",
        contact_phone="+254700000001",
        service_interest="Social media marketing",
        timeline="This month",
        intent="buying",
    )

    lead_id = await crm.create_lead(
        conversation_id="conversation-1",
        qualification=qualification,
    )

    assert lead_id == "CRM-LEAD-0007"
    assert client.created == []


@pytest.mark.asyncio
async def test_qualified_lead_uses_writable_erpnext_name_fields():
    client = FakeERPNextClient()
    crm = ERPNextCRM(client)
    qualification = QualificationState(
        contact_name="Amina Hassan",
        business_name="Coast Traders",
        contact_phone="+254700000001",
        service_interest="Social media marketing",
        timeline="This month",
        intent="buying",
    )

    lead_id = await crm.create_lead(
        conversation_id="conversation-2",
        qualification=qualification,
    )

    assert lead_id == "LEAD-0001"
    assert client.created == [
        (
            "Lead",
            {
                "first_name": "Amina",
                "last_name": "Hassan",
                "status": "Lead",
                "company_name": "Coast Traders",
                "mobile_no": "+254700000001",
            },
        )
    ]


@pytest.mark.asyncio
async def test_business_name_can_supply_required_lead_first_name():
    client = FakeERPNextClient()
    crm = ERPNextCRM(client)
    qualification = QualificationState(
        business_name="Coast Traders",
        contact_phone="+254700000001",
        service_interest="Social media marketing",
        timeline="This month",
        intent="buying",
    )

    await crm.create_lead(conversation_id="conversation-2b", qualification=qualification)

    assert client.created[0][1]["first_name"] == "Coast"
    assert client.created[0][1]["last_name"] == "Traders"


@pytest.mark.asyncio
async def test_unqualified_conversation_cannot_create_lead():
    client = FakeERPNextClient()
    crm = ERPNextCRM(client)
    qualification = QualificationState(
        contact_name="Amina",
        service_interest="Social media marketing",
        intent="researching",
    )

    with pytest.raises(CRMValidationError, match="Only qualified"):
        await crm.create_lead(conversation_id="conversation-3", qualification=qualification)


@pytest.mark.asyncio
async def test_create_opportunity_sends_all_verified_required_fields():
    client = FakeERPNextClient()
    crm = ERPNextCRM(client)

    opportunity_id = await crm.create_opportunity(
        lead_id="CRM-LEAD-0001",
        title="Coast Traders — social media campaign",
        competitor="Known Competitor",
        rate=Decimal("25000.00"),
    )

    assert opportunity_id == "OPPORTUNITY-0001"
    doctype, values = client.created[0]
    assert doctype == "Opportunity"
    assert values == {
        "naming_series": "CRM-OPP-.YYYY.-",
        "opportunity_from": "Lead",
        "party_name": "CRM-LEAD-0001",
        "title": "Coast Traders — social media campaign",
        "status": "Open",
        "company": "Play Book Media",
        "transaction_date": date.today().isoformat(),
        "competitor": "Known Competitor",
        "rate": 25000.0,
    }
    assert "amount" not in values
    assert "base_amount" not in values
    assert "opportunity_type" not in values


@pytest.mark.asyncio
async def test_opportunity_requires_explicit_competitor_and_rate():
    client = FakeERPNextClient()
    crm = ERPNextCRM(client)

    with pytest.raises(CRMValidationError, match="valid ERPNext Competitor"):
        await crm.create_opportunity(
            lead_id="CRM-LEAD-0001",
            title="Campaign",
            competitor=" ",
            rate=0,
        )

    with pytest.raises(CRMValidationError, match="non-negative"):
        await crm.create_opportunity(
            lead_id="CRM-LEAD-0001",
            title="Campaign",
            competitor="Known Competitor",
            rate=-1,
        )

    assert client.created == []


@pytest.mark.asyncio
async def test_create_followup_links_to_lead_and_rejects_past_dates():
    client = FakeERPNextClient()
    crm = ERPNextCRM(client)
    due_date = date.today() + timedelta(days=1)

    todo_id = await crm.create_followup(
        lead_id="CRM-LEAD-0001",
        description="Call the prospect to confirm campaign budget.",
        due_date=due_date,
        allocated_to="sales@example.com",
    )

    assert todo_id == "TODO-0001"
    assert client.created[0] == (
        "ToDo",
        {
            "description": "Call the prospect to confirm campaign budget.",
            "reference_type": "Lead",
            "reference_name": "CRM-LEAD-0001",
            "date": due_date.isoformat(),
            "status": "Open",
            "allocated_to": "sales@example.com",
        },
    )

    with pytest.raises(CRMValidationError, match="cannot be in the past"):
        await crm.create_followup(
            lead_id="CRM-LEAD-0001",
            description="Too late",
            due_date=date.today() - timedelta(days=1),
        )

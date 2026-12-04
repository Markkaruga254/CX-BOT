import pytest

from app.agent.schemas import AgentTurn, QualificationExtraction, QualificationRequest
from app.agent.service import LeadQualificationAgent


class FakeConversationalProvider:
    def __init__(self):
        self.calls = []

    async def respond(self, *, message, previous_state, history, agency_context=None):
        self.calls.append(
            {
                "message": message,
                "previous_state": previous_state,
                "history": history,
                "agency_context": agency_context,
            }
        )
        if "services" in message.lower():
            return AgentTurn(
                reply=(
                    "I can help you explore the agency's marketing support. "
                    "Are you looking to grow awareness, generate leads, or improve conversions?"
                ),
                extraction=QualificationExtraction(intent="researching"),
            )
        if "generate more leads" in message.lower():
            return AgentTurn(
                reply=(
                    "I hear you want lead generation. Which channel are you considering, "
                    "and when would you like to begin?"
                ),
                extraction=QualificationExtraction(
                    service_interest="lead generation",
                    intent="buying",
                    summary="Wants to generate more leads",
                ),
            )
        return AgentTurn(
            reply="Thanks, I have those details. Your enquiry is ready for team review.",
            extraction=QualificationExtraction(
                contact_name="Amina",
                timeline="this month",
                intent="buying",
            ),
        )


@pytest.mark.asyncio
async def test_start_is_a_real_welcome_and_does_not_call_model():
    provider = FakeConversationalProvider()
    agent = LeadQualificationAgent(provider)

    result = await agent.handle(
        QualificationRequest(conversation_id="conversation-1", message="/start")
    )

    assert "Hello!" in result.reply
    assert "What would you like help with?" in result.reply
    assert provider.calls == []
    assert result.lead_id is None


@pytest.mark.asyncio
async def test_different_questions_get_contextual_responses():
    provider = FakeConversationalProvider()
    agent = LeadQualificationAgent(provider)

    services = await agent.handle(
        QualificationRequest(
            conversation_id="conversation-2",
            message="What are your services?",
        )
    )
    leads = await agent.handle(
        QualificationRequest(
            conversation_id="conversation-2",
            message="I want to generate more leads",
        )
    )

    assert services.reply != leads.reply
    assert "awareness" in services.reply
    assert "lead generation" in leads.reply
    assert len(provider.calls) == 2
    assert provider.calls[0]["agency_context"] is None


@pytest.mark.asyncio
async def test_multi_turn_qualification_preserves_facts_without_external_crm_write():
    provider = FakeConversationalProvider()
    agent = LeadQualificationAgent(provider)

    first = await agent.handle(
        QualificationRequest(
            conversation_id="conversation-3",
            message="I want to generate more leads",
        )
    )
    second = await agent.handle(
        QualificationRequest(
            conversation_id="conversation-3",
            message="I'm Amina and I want to start this month",
            previous_state=first.qualification,
        )
    )

    assert first.qualification.service_interest == "lead generation"
    assert second.qualification.contact_name == "Amina"
    assert second.qualification.timeline == "this month"
    assert second.qualification.status == "qualified"
    assert second.lead_id is None

from uuid import uuid4

import pytest
from sqlalchemy import select

from app.agent.schemas import (
    AgentActionProposal,
    AgentTurn,
    QualificationExtraction,
    QualificationRequest,
)
from app.agent.service import LeadQualificationAgent
from app.db.database import Database
from app.db.models import (
    ApprovalRequest,
    Conversation,
    FollowUp,
    Lead,
    Opportunity,
)
from app.db.repository import ConversationRepository


def test_followup_action_requires_timezone_and_future_date():
    with pytest.raises(ValueError, match="timezone"):
        AgentActionProposal(
            action_type="follow_up.create",
            due_at="2027-01-15T10:00:00",
            description="Call the customer",
        )


def test_opportunity_action_requires_title():
    with pytest.raises(ValueError, match="title"):
        AgentActionProposal(action_type="opportunity.create")


@pytest.mark.asyncio
async def test_customer_agent_actions_do_not_create_approval_or_crm_records():
    database = Database("sqlite+aiosqlite:///:memory:")
    await database.initialize()
    conversation_id = str(uuid4())
    lead_id = str(uuid4())
    async with database.sessions() as session:
        session.add_all(
            [
                Conversation(
                    id=conversation_id,
                    channel="telegram",
                    external_chat_id="agent-action-customer",
                    status="open",
                    qualification_state={"status": "qualified"},
                ),
                Lead(
                    id=lead_id,
                    conversation_id=conversation_id,
                    contact_name="Amina",
                    service_interest="SEO",
                    intent="buying",
                    summary="Interested in SEO",
                    qualification_confidence=0.95,
                    status="qualified",
                    source_channel="telegram",
                ),
            ]
        )
        await session.commit()

    try:
        async with database.sessions() as session:
            await ConversationRepository(session).save_agent_turn(
                conversation_id=conversation_id,
                update_id="agent-action-1",
                qualification_state={"status": "in_progress", "intent": "buying"},
                reply="I can help with that.",
                actions=[
                    {
                        "action_type": "opportunity.create",
                        "title": "Monthly SEO retainer",
                        "service_name": "SEO",
                        "amount": "50000",
                        "currency": "KES",
                    },
                    {
                        "action_type": "follow_up.create",
                        "due_at": "2027-01-15T10:00:00+03:00",
                        "description": "Call Amina about the SEO proposal",
                    },
                ],
            )
            assert await session.scalar(select(ApprovalRequest.id)) is None
            assert await session.scalar(select(Opportunity.id)) is None
            assert await session.scalar(select(FollowUp.id)) is None
    finally:
        await database.close()

@pytest.mark.asyncio
async def test_agent_returns_only_schema_validated_action_proposals():
    class Provider:
        async def respond(
            self, *, message, previous_state, history, agency_context=None
        ):
            return AgentTurn(
                reply="I can ask the team to call you at that time.",
                extraction=QualificationExtraction(
                    service_interest="SEO",
                    intent="buying",
                ),
                actions=[
                    AgentActionProposal(
                        action_type="follow_up.create",
                        due_at="2027-01-15T10:00:00+03:00",
                        description="Call the customer about SEO",
                    )
                ],
            )

    agent = LeadQualificationAgent(Provider())
    result = await agent.handle(
        QualificationRequest(
            conversation_id="agent-action-conversation",
            message="Please call me on 15 January at 10am",
        )
    )
    assert len(result.actions) == 1
    assert result.actions[0].action_type == "follow_up.create"
    assert result.actions[0].due_at.utcoffset().total_seconds() == 10800

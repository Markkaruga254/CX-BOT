from datetime import UTC, datetime
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.agent.schemas import AgentActionProposal
from app.db.database import Database
from app.db.models import (
    ApprovalRequest,
    Conversation,
    FollowUp,
    Lead,
    Opportunity,
    StaffMember,
)
from app.db.repository import ConversationRepository
from app.services.approval_service import ApprovalService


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
async def test_agent_actions_become_approval_requests_not_direct_crm_writes():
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
                StaffMember(
                    id=str(uuid4()),
                    telegram_user_id=7200,
                    display_name="Sales reviewer",
                    role="sales",
                    is_active=True,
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
                reply="I will prepare this for the team to review.",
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
            proposals = (
                await session.scalars(
                    select(ApprovalRequest).where(
                        ApprovalRequest.action_type.in_(
                            ["opportunity.create", "follow_up.create"]
                        )
                    )
                )
            ).all()
            assert {item.action_type for item in proposals} == {
                "opportunity.create",
                "follow_up.create",
            }
            assert all(item.status == "pending" for item in proposals)
            assert await session.scalar(select(Opportunity.id)) is None
            assert await session.scalar(select(FollowUp.id)) is None

            for proposal in proposals:
                reviewed = await ApprovalService(session).review(
                    request_id=proposal.id,
                    telegram_user_id=7200,
                    approve=True,
                )
                assert reviewed.status == "executed"

            opportunity = await session.scalar(select(Opportunity))
            follow_up = await session.scalar(select(FollowUp))
            assert opportunity is not None
            assert opportunity.title == "Monthly SEO retainer"
            assert opportunity.amount == 50000
            assert follow_up is not None
            assert follow_up.lead_id == lead_id
            assert follow_up.description == "Call Amina about the SEO proposal"
            assert follow_up.due_at.astimezone(UTC).hour == 7
    finally:
        await database.close()

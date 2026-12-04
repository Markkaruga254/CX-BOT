import pytest
from sqlalchemy import select

from app.db.database import Database
from app.db.models import AgencyKnowledge, AgencyService
from app.services.agency_context import AgencyContextService


@pytest.mark.asyncio
async def test_context_contains_active_services_and_verified_knowledge_only():
    database = Database("sqlite+aiosqlite:///:memory:")
    await database.initialize()
    async with database.sessions() as session:
        session.add_all(
            [
                AgencyService(
                    id="service-1",
                    name="Social media management",
                    description="Monthly social media planning and publishing",
                    target_customer="Growing SMEs",
                    public_price=25000,
                    currency="KES",
                    is_active=True,
                ),
                AgencyService(
                    id="service-2",
                    name="Archived service",
                    description="No longer offered",
                    is_active=False,
                ),
                AgencyKnowledge(
                    id="knowledge-1",
                    category="pricing",
                    question="Do you offer monthly retainers?",
                    answer="Yes, subject to a signed proposal.",
                    verification_status="verified",
                ),
                AgencyKnowledge(
                    id="knowledge-2",
                    category="pricing",
                    question="Can you guarantee 10x growth?",
                    answer="Yes, guaranteed.",
                    verification_status="draft",
                ),
            ]
        )
        await session.commit()
        context = await AgencyContextService(session).build()

    try:
        assert "Social media management" in context
        assert "KES 25,000.00" in context
        assert "Do you offer monthly retainers?" in context
        assert "Archived service" not in context
        assert "10x growth" not in context
    finally:
        await database.close()

from datetime import UTC
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import select

from app.db.database import Database
from app.db.models import ApprovalRequest, AuditEvent, FollowUp, Lead, Opportunity, StaffMember
from app.integrations.telegram import TelegramClient, TelegramUpdate
from app.services.approval_service import ApprovalService
from app.services.outbound_dispatcher import OutboundMessageDispatcher
from app.services.staff_telegram_handler import StaffTelegramHandler


def staff_update(telegram_id: int, text: str) -> TelegramUpdate:
    return TelegramUpdate.model_validate(
        {
            "update_id": 881,
            "message": {
                "message_id": 881,
                "date": 1796256000,
                "from": {"id": telegram_id, "first_name": "PBM Staff"},
                "chat": {"id": telegram_id, "type": "private"},
                "text": text,
            },
        }
    )


@pytest.mark.asyncio
async def test_sales_can_read_pipeline_and_leads_but_marketing_cannot():
    database = Database("sqlite+aiosqlite:///:memory:")
    await database.initialize()
    async with database.sessions() as session:
        sales = StaffMember(
            id=str(uuid4()),
            telegram_user_id=7001,
            display_name="Sales",
            role="sales",
            is_active=True,
        )
        marketing = StaffMember(
            id=str(uuid4()),
            telegram_user_id=7002,
            display_name="Marketing",
            role="marketing",
            is_active=True,
        )
        lead = Lead(
            id=str(uuid4()),
            contact_name="Nia",
            service_interest="Social media management",
            intent="buying",
            summary="Interested in a monthly package",
            qualification_confidence=0.9,
            status="qualified",
            source_channel="telegram",
        )
        session.add_all([sales, marketing, lead])
        await session.commit()

    telegram = TelegramClient(
        "test-token",
        transport=httpx.MockTransport(
            lambda request: httpx.Response(
                200, json={"ok": True, "result": {"message_id": 1}}
            )
        ),
    )
    handler = StaffTelegramHandler(
        database=database,
        dispatcher=OutboundMessageDispatcher(database=database, telegram=telegram),
    )
    try:
        leads = await handler.handle(staff_update(7001, "/leads qualified"))
        pipeline = await handler.handle(staff_update(7001, "/pipeline"))
        denied = await handler.handle(staff_update(7002, "/leads"))
        assert "Nia" in leads
        assert "qualified" in pipeline
        assert "Only admin or sales" in denied
    finally:
        await database.close()


@pytest.mark.asyncio
async def test_followup_is_only_created_after_staff_approval():
    database = Database("sqlite+aiosqlite:///:memory:")
    await database.initialize()
    lead_id = str(uuid4())
    staff_id = str(uuid4())
    async with database.sessions() as session:
        session.add_all(
            [
                Lead(
                    id=lead_id,
                    contact_name="Amina",
                    service_interest="SEO",
                    intent="buying",
                    summary="SEO enquiry",
                    qualification_confidence=0.95,
                    status="qualified",
                    source_channel="telegram",
                ),
                StaffMember(
                    id=staff_id,
                    telegram_user_id=7010,
                    display_name="Sales operator",
                    role="sales",
                    is_active=True,
                ),
            ]
        )
        await session.commit()

    telegram = TelegramClient(
        "test-token",
        transport=httpx.MockTransport(
            lambda request: httpx.Response(
                200, json={"ok": True, "result": {"message_id": 1}}
            )
        ),
    )
    handler = StaffTelegramHandler(
        database=database,
        dispatcher=OutboundMessageDispatcher(database=database, telegram=telegram),
    )
    try:
        response = await handler.handle(
            staff_update(
                7010,
                f"/propose-followup {lead_id[:8]} 2027-01-15T10:00:00+03:00 | "
                "Call Amina to discuss the SEO proposal",
            )
        )
        assert "submitted for staff approval" in response
        async with database.sessions() as session:
            approval = await session.scalar(
                select(ApprovalRequest).where(
                    ApprovalRequest.action_type == "follow_up.create"
                )
            )
            assert approval is not None
            assert approval.status == "pending"
            assert approval.requested_by_staff_id == staff_id
            assert approval.payload["description"].startswith("Call Amina")
            assert await session.scalar(select(FollowUp.id)) is None
            audit = await session.scalar(
                select(AuditEvent).where(
                    AuditEvent.action == "follow_up.approval_requested"
                )
            )
            assert audit is not None
            reviewed = await ApprovalService(session).review(
                request_id=approval.id,
                telegram_user_id=7010,
                approve=True,
            )
            assert reviewed.status == "executed"
            follow_up = await session.get(FollowUp, reviewed.target_id)
            assert follow_up is not None
            assert follow_up.lead_id == lead_id
            assert follow_up.assigned_to_staff_id == staff_id
            assert follow_up.due_at.astimezone(UTC).hour == 7
    finally:
        await database.close()


@pytest.mark.asyncio
async def test_followup_requires_timezone_and_future_due_date():
    database = Database("sqlite+aiosqlite:///:memory:")
    await database.initialize()
    lead_id = str(uuid4())
    async with database.sessions() as session:
        session.add_all(
            [
                Lead(
                    id=lead_id,
                    contact_name="Amina",
                    service_interest="SEO",
                    intent="buying",
                    summary="SEO enquiry",
                    qualification_confidence=0.95,
                    status="qualified",
                    source_channel="telegram",
                ),
                StaffMember(
                    id=str(uuid4()),
                    telegram_user_id=7011,
                    display_name="Sales operator",
                    role="sales",
                    is_active=True,
                ),
            ]
        )
        await session.commit()
    telegram = TelegramClient(
        "test-token",
        transport=httpx.MockTransport(
            lambda request: httpx.Response(
                200, json={"ok": True, "result": {"message_id": 1}}
            )
        ),
    )
    handler = StaffTelegramHandler(
        database=database,
        dispatcher=OutboundMessageDispatcher(database=database, telegram=telegram),
    )
    try:
        no_timezone = await handler.handle(
            staff_update(
                7011,
                f"/propose-followup {lead_id[:8]} 2027-01-15T10:00:00 | Call customer",
            )
        )
        past = await handler.handle(
            staff_update(
                7011,
                f"/propose-followup {lead_id[:8]} 2020-01-15T10:00:00+03:00 | Call customer",
            )
        )
        assert "must include a timezone" in no_timezone
        assert "must be in the future" in past
        async with database.sessions() as session:
            assert await session.scalar(select(ApprovalRequest.id)) is None
    finally:
        await database.close()


@pytest.mark.asyncio
async def test_opportunity_is_created_only_after_approval():
    database = Database("sqlite+aiosqlite:///:memory:")
    await database.initialize()
    lead_id = str(uuid4())
    async with database.sessions() as session:
        session.add_all(
            [
                Lead(
                    id=lead_id,
                    contact_name="Nia",
                    service_interest="Social media management",
                    intent="buying",
                    summary="Wants a monthly package",
                    qualification_confidence=0.91,
                    status="qualified",
                    source_channel="telegram",
                ),
                StaffMember(
                    id=str(uuid4()),
                    telegram_user_id=7020,
                    display_name="Sales",
                    role="sales",
                    is_active=True,
                ),
            ]
        )
        await session.commit()
    telegram = TelegramClient(
        "test-token",
        transport=httpx.MockTransport(
            lambda request: httpx.Response(
                200, json={"ok": True, "result": {"message_id": 1}}
            )
        ),
    )
    handler = StaffTelegramHandler(
        database=database,
        dispatcher=OutboundMessageDispatcher(database=database, telegram=telegram),
    )
    try:
        response = await handler.handle(
            staff_update(
                7020,
                f"/propose-opportunity {lead_id[:8]} | Monthly social media retainer | 65000 KES",
            )
        )
        assert "submitted for staff approval" in response
        async with database.sessions() as session:
            approval = await session.scalar(
                select(ApprovalRequest).where(
                    ApprovalRequest.action_type == "opportunity.create"
                )
            )
            assert approval is not None
            assert approval.status == "pending"
            assert await session.scalar(select(Opportunity.id)) is None
            reviewed = await ApprovalService(session).review(
                request_id=approval.id,
                telegram_user_id=7020,
                approve=True,
            )
            opportunity = await session.get(Opportunity, reviewed.target_id)
            assert reviewed.status == "executed"
            assert opportunity is not None
            assert opportunity.lead_id == lead_id
            assert opportunity.title == "Monthly social media retainer"
            assert opportunity.amount == 65000
            assert opportunity.currency == "KES"
    finally:
        await database.close()

from uuid import uuid4

import httpx
import pytest
from sqlalchemy import select

from app.db.database import Database
from app.db.models import AgencyKnowledge, AuditEvent, StaffMember
from app.integrations.telegram import TelegramClient, TelegramUpdate
from app.services.agency_context import AgencyContextService
from app.services.outbound_dispatcher import OutboundMessageDispatcher
from app.services.staff_telegram_handler import StaffTelegramHandler


def update(telegram_id: int, text: str, update_id: int) -> TelegramUpdate:
    return TelegramUpdate.model_validate(
        {
            "update_id": update_id,
            "message": {
                "message_id": update_id,
                "date": 1796256000,
                "from": {"id": telegram_id, "first_name": "PBM Staff"},
                "chat": {"id": telegram_id, "type": "private"},
                "text": text,
            },
        }
    )


@pytest.mark.asyncio
async def test_knowledge_requires_admin_verification_before_agent_use():
    database = Database("sqlite+aiosqlite:///:memory:")
    await database.initialize()
    sales_id = str(uuid4())
    admin_id = str(uuid4())
    async with database.sessions() as session:
        session.add_all(
            [
                StaffMember(
                    id=sales_id,
                    telegram_user_id=7101,
                    display_name="Sales",
                    role="sales",
                    is_active=True,
                ),
                StaffMember(
                    id=admin_id,
                    telegram_user_id=7102,
                    display_name="Admin",
                    role="admin",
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
        proposed = await handler.handle(
            update(
                7101,
                "/propose-knowledge pricing | Do you offer monthly retainers? | "
                "Yes. Monthly retainers start after a signed scope and proposal. | "
                "PBM pricing policy approved 2026-12-01",
                8811,
            )
        )
        assert "An admin must verify" in proposed
        async with database.sessions() as session:
            record = await session.scalar(select(AgencyKnowledge))
            assert record.verification_status == "draft"
            context = await AgencyContextService(session).build()
            assert "Do you offer monthly retainers?" not in context
            denied = await handler.handle(
                update(7101, f"/verify-knowledge {record.id[:8]}", 8812)
            )
            assert "Only admin staff" in denied
            verified = await handler.handle(
                update(7102, f"/verify-knowledge {record.id[:8]}", 8813)
            )
            assert "verified and available" in verified
            await session.refresh(record)
            assert record.verification_status == "verified"
            assert record.verified_by_staff_id == admin_id
            context = await AgencyContextService(session).build()
            assert "Do you offer monthly retainers?" in context
            archived = await handler.handle(
                update(7102, f"/archive-knowledge {record.id[:8]}", 8814)
            )
            assert "archived" in archived
            await session.refresh(record)
            assert record.verification_status == "archived"
            context = await AgencyContextService(session).build()
            assert "Do you offer monthly retainers?" not in context
            audit_actions = (
                await session.scalars(
                    select(AuditEvent.action).where(
                        AuditEvent.entity_type == "agency_knowledge"
                    )
                )
            ).all()
            assert set(audit_actions) == {
                "agency_knowledge.proposed",
                "agency_knowledge.verified",
                "agency_knowledge.archived",
            }
    finally:
        await database.close()

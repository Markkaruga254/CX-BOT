from uuid import uuid4

import httpx
import pytest

from app.db.database import Database
from app.db.models import Conversation, StaffMember
from app.integrations.telegram import TelegramClient, TelegramUpdate
from app.services.outbound_dispatcher import OutboundMessageDispatcher
from app.services.staff_telegram_handler import StaffTelegramHandler


@pytest.mark.asyncio
async def test_staff_customer_inbox_is_limited_to_assigned_conversations():
    database = Database("sqlite+aiosqlite:///:memory:")
    await database.initialize()
    staff_id = str(uuid4())
    other_staff_id = str(uuid4())
    assigned_id = str(uuid4())
    private_id = str(uuid4())
    async with database.sessions() as session:
        session.add_all(
            [
                StaffMember(
                    id=staff_id,
                    telegram_user_id=701,
                    display_name="Assigned Agent",
                    role="sales",
                    is_active=True,
                ),
                StaffMember(
                    id=other_staff_id,
                    telegram_user_id=702,
                    display_name="Other Agent",
                    role="sales",
                    is_active=True,
                ),
                Conversation(
                    id=assigned_id,
                    channel="telegram",
                    external_chat_id="70101",
                    external_user_id="70101",
                    first_name="Assigned Customer",
                    assigned_to_staff_id=staff_id,
                ),
                Conversation(
                    id=private_id,
                    channel="telegram",
                    external_chat_id="70202",
                    external_user_id="70202",
                    first_name="Private Customer",
                    assigned_to_staff_id=other_staff_id,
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
        inbox = await handler.handle(
            TelegramUpdate.model_validate(
                {
                    "update_id": 70101,
                    "message": {
                        "message_id": 1,
                        "date": 1796428800,
                        "from": {"id": 701, "first_name": "Assigned Agent"},
                        "chat": {"id": 701, "type": "private"},
                        "text": "/customers",
                    },
                }
            )
        )
        assert assigned_id[:8] in inbox
        assert "Assigned Customer" in inbox
        assert private_id[:8] not in inbox
        assert "Private Customer" not in inbox

        private_detail = await handler.handle(
            TelegramUpdate.model_validate(
                {
                    "update_id": 70102,
                    "message": {
                        "message_id": 2,
                        "date": 1796428800,
                        "from": {"id": 701, "first_name": "Assigned Agent"},
                        "chat": {"id": 701, "type": "private"},
                        "text": f"/conversation {private_id[:8]}",
                    },
                }
            )
        )
        assert "not found in your assigned workload" in private_detail
    finally:
        await database.close()

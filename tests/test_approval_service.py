from datetime import UTC, datetime
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.db.models import (
    ApprovalRequest,
    AuditEvent,
    Base,
    Conversation,
    Lead,
    Message,
    OutboundMessage,
    ReplyDraft,
    StaffMember,
)
from app.services.approval_service import (
    ApprovalError,
    ApprovalService,
    StaffAuthorizationError,
)


@pytest.fixture
async def session_factory():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    yield factory
    await engine.dispose()


def lead_payload(conversation_id: str) -> dict:
    return {
        "conversation_id": conversation_id,
        "contact_name": "Nia",
        "business_name": "Nia Studio",
        "contact_phone": "+254700000001",
        "contact_email": None,
        "service_interest": "social media marketing",
        "budget_range": "KES 20,000-30,000",
        "timeline": "this month",
        "location": "Mombasa",
        "intent": "buying",
        "summary": "Interested in a monthly social media package",
        "confidence": 0.94,
        "source_channel": "telegram",
        "status": "qualified",
    }


@pytest.mark.asyncio
async def test_sales_approval_creates_lead_and_audit_event(session_factory):
    async with session_factory() as session:
        conversation = Conversation(
            id=str(uuid4()),
            channel="telegram",
            external_chat_id="1001",
            status="open",
            qualification_state={"status": "qualified"},
        )
        staff = StaffMember(
            id=str(uuid4()),
            telegram_user_id=7001,
            display_name="Sales reviewer",
            role="sales",
            is_active=True,
        )
        session.add_all([conversation, staff])
        await session.flush()

        payload = lead_payload(conversation.id)
        approval = ApprovalRequest(
            id=str(uuid4()),
            action_type="lead.create",
            status="pending",
            target_type="lead",
            conversation_id=conversation.id,
            idempotency_key=f"lead.create:{conversation.id}",
            payload=payload,
            payload_hash=ApprovalService._hash_payload(payload),
        )
        session.add(approval)
        await session.commit()

        reviewed = await ApprovalService(session).review(
            request_id=approval.id,
            telegram_user_id=7001,
            approve=True,
        )

        lead = await session.scalar(select(Lead).where(Lead.conversation_id == conversation.id))
        audit = await session.scalar(
            select(AuditEvent).where(AuditEvent.action == "lead.created")
        )
        assert reviewed.status == "executed"
        assert lead is not None
        assert lead.contact_name == "Nia"
        assert lead.status == "qualified"
        assert audit is not None
        assert audit.actor_staff_id == staff.id
        assert audit.approval_request_id == approval.id


@pytest.mark.asyncio
async def test_marketing_role_cannot_approve_crm_write(session_factory):
    async with session_factory() as session:
        conversation = Conversation(
            id=str(uuid4()),
            channel="telegram",
            external_chat_id="1002",
            status="open",
            qualification_state={},
        )
        staff = StaffMember(
            id=str(uuid4()),
            telegram_user_id=7002,
            display_name="Marketing reviewer",
            role="marketing",
            is_active=True,
        )
        session.add_all([conversation, staff])
        await session.flush()
        payload = lead_payload(conversation.id)
        approval = ApprovalRequest(
            id=str(uuid4()),
            action_type="lead.create",
            status="pending",
            target_type="lead",
            conversation_id=conversation.id,
            idempotency_key=f"lead.create:{conversation.id}",
            payload=payload,
            payload_hash=ApprovalService._hash_payload(payload),
        )
        session.add(approval)
        await session.commit()

        with pytest.raises(StaffAuthorizationError):
            await ApprovalService(session).review(
                request_id=approval.id,
                telegram_user_id=7002,
                approve=True,
            )
        assert await session.scalar(select(Lead.id)) is None


@pytest.mark.asyncio
async def test_reply_approval_marks_ready_but_never_sends_message(session_factory):
    async with session_factory() as session:
        conversation = Conversation(
            id=str(uuid4()),
            channel="telegram",
            external_chat_id="1003",
            status="open",
            qualification_state={},
        )
        staff = StaffMember(
            id=str(uuid4()),
            telegram_user_id=7003,
            display_name="Marketing reviewer",
            role="marketing",
            is_active=True,
        )
        session.add_all([conversation, staff])
        await session.flush()

        draft = ReplyDraft(
            id=str(uuid4()),
            conversation_id=conversation.id,
            source_update_id="9001",
            body="Thanks for reaching out. Our team will follow up.",
            status="pending",
            conversation_updated_at=datetime.now(UTC),
        )
        session.add(draft)
        await session.flush()
        payload = {
            "draft_id": draft.id,
            "conversation_id": conversation.id,
            "source_update_id": "9001",
            "body": draft.body,
        }
        approval = ApprovalRequest(
            id=str(uuid4()),
            action_type="reply.send",
            status="pending",
            target_type="reply_draft",
            target_id=draft.id,
            conversation_id=conversation.id,
            reply_draft_id=draft.id,
            idempotency_key="reply.send:9001",
            payload=payload,
            payload_hash=ApprovalService._hash_payload(payload),
        )
        session.add(approval)
        await session.commit()

        reviewed = await ApprovalService(session).review(
            request_id=approval.id,
            telegram_user_id=7003,
            approve=True,
        )
        await session.refresh(draft)
        assert reviewed.status == "approved"
        assert draft.status == "approved"
        assert draft.sent_message_id is None
        assert draft.reviewed_by_staff_id == staff.id
        outbox = await session.scalar(select(OutboundMessage))
        assert outbox.status == "pending"
        assert outbox.approval_request_id == approval.id


@pytest.mark.asyncio
async def test_rejected_reply_requires_reason_and_records_rejection(session_factory):
    async with session_factory() as session:
        conversation = Conversation(
            id=str(uuid4()),
            channel="telegram",
            external_chat_id="1004",
            status="open",
            qualification_state={},
        )
        staff = StaffMember(
            id=str(uuid4()),
            telegram_user_id=7004,
            display_name="Admin reviewer",
            role="admin",
            is_active=True,
        )
        session.add_all([conversation, staff])
        await session.flush()
        draft = ReplyDraft(
            id=str(uuid4()),
            conversation_id=conversation.id,
            source_update_id="9002",
            body="Unverified pricing promise",
            status="pending",
            conversation_updated_at=datetime.now(UTC),
        )
        session.add(draft)
        await session.flush()
        payload = {"draft_id": draft.id, "body": draft.body}
        approval = ApprovalRequest(
            id=str(uuid4()),
            action_type="reply.send",
            status="pending",
            target_type="reply_draft",
            target_id=draft.id,
            conversation_id=conversation.id,
            reply_draft_id=draft.id,
            idempotency_key="reply.send:9002",
            payload=payload,
            payload_hash=ApprovalService._hash_payload(payload),
        )
        session.add(approval)
        await session.commit()

        with pytest.raises(ValueError, match="reason is required"):
            await ApprovalService(session).review(
                request_id=approval.id,
                telegram_user_id=7004,
                approve=False,
            )
        rejected = await ApprovalService(session).review(
            request_id=approval.id,
            telegram_user_id=7004,
            approve=False,
            rejection_reason="Contains an unverified price",
        )
        await session.refresh(draft)
        assert rejected.status == "rejected"
        assert draft.status == "rejected"
        assert rejected.rejection_reason == "Contains an unverified price"


@pytest.mark.asyncio
async def test_modified_approval_payload_is_marked_stale(session_factory):
    async with session_factory() as session:
        staff = StaffMember(
            id=str(uuid4()),
            telegram_user_id=7005,
            display_name="Admin reviewer",
            role="admin",
            is_active=True,
        )
        conversation = Conversation(
            id=str(uuid4()),
            channel="telegram",
            external_chat_id="1005",
            status="open",
            qualification_state={},
        )
        session.add_all([staff, conversation])
        await session.flush()
        payload = lead_payload(conversation.id)
        approval = ApprovalRequest(
            id=str(uuid4()),
            action_type="lead.create",
            status="pending",
            target_type="lead",
            conversation_id=conversation.id,
            idempotency_key="lead.create:tamper",
            payload=payload,
            payload_hash=ApprovalService._hash_payload(payload),
        )
        session.add(approval)
        await session.commit()

        approval.payload = {**approval.payload, "contact_name": "Changed after review"}
        await session.commit()
        with pytest.raises(ApprovalError, match="payload changed"):
            await ApprovalService(session).review(
                request_id=approval.id,
                telegram_user_id=7005,
                approve=True,
            )
        await session.refresh(approval)
        assert approval.status == "stale"
        assert await session.scalar(select(Lead.id)) is None


@pytest.mark.asyncio
async def test_newer_inbound_message_invalidates_reply_before_worker_runs(session_factory):
    from datetime import timedelta

    async with session_factory() as session:
        now = datetime.now(UTC)
        old_revision = now - timedelta(minutes=1)
        conversation = Conversation(
            id=str(uuid4()),
            channel="telegram",
            external_chat_id="1006",
            status="open",
            qualification_state={},
            updated_at=now,
        )
        staff = StaffMember(
            id=str(uuid4()),
            telegram_user_id=7006,
            display_name="Marketing reviewer",
            role="marketing",
            is_active=True,
        )
        session.add_all([conversation, staff])
        await session.flush()
        draft = ReplyDraft(
            id=str(uuid4()),
            conversation_id=conversation.id,
            source_update_id="9003",
            body="Earlier reply",
            status="pending",
            conversation_updated_at=old_revision,
        )
        session.add(draft)
        await session.flush()
        payload = {
            "draft_id": draft.id,
            "conversation_id": conversation.id,
            "source_update_id": "9003",
            "body": draft.body,
            "conversation_updated_at": old_revision.isoformat(),
        }
        approval = ApprovalRequest(
            id=str(uuid4()),
            action_type="reply.send",
            status="pending",
            target_type="reply_draft",
            target_id=draft.id,
            conversation_id=conversation.id,
            reply_draft_id=draft.id,
            idempotency_key="reply.send:9003",
            payload=payload,
            payload_hash=ApprovalService._hash_payload(payload),
        )
        session.add(approval)
        await session.commit()

        with pytest.raises(ApprovalError, match="Conversation changed"):
            await ApprovalService(session).review(
                request_id=approval.id,
                telegram_user_id=7006,
                approve=True,
            )
        await session.refresh(draft)
        await session.refresh(approval)
        assert draft.status == "stale"
        assert approval.status == "stale"


@pytest.mark.asyncio
async def test_approved_reply_outbox_sends_once_and_records_delivery():
    import httpx

    from app.db.database import Database
    from app.integrations.telegram import TelegramClient
    from app.services.outbound_dispatcher import OutboundMessageDispatcher

    database = Database("sqlite+aiosqlite:///:memory:")
    await database.initialize()
    now = datetime.now(UTC)
    async with database.sessions() as session:
        conversation = Conversation(
            id=str(uuid4()),
            channel="telegram",
            external_chat_id="12001",
            status="open",
            qualification_state={},
            updated_at=now,
        )
        staff = StaffMember(
            id=str(uuid4()),
            telegram_user_id=7201,
            display_name="Marketing reviewer",
            role="marketing",
            is_active=True,
        )
        session.add_all([conversation, staff])
        await session.flush()
        draft = ReplyDraft(
            id=str(uuid4()),
            conversation_id=conversation.id,
            source_update_id="9201",
            body="Thanks. Our team will contact you shortly.",
            status="pending",
            conversation_updated_at=now,
        )
        session.add(draft)
        await session.flush()
        payload = {
            "draft_id": draft.id,
            "conversation_id": conversation.id,
            "source_update_id": "9201",
            "body": draft.body,
            "conversation_updated_at": now.isoformat(),
        }
        approval = ApprovalRequest(
            id=str(uuid4()),
            action_type="reply.send",
            status="pending",
            target_type="reply_draft",
            target_id=draft.id,
            conversation_id=conversation.id,
            reply_draft_id=draft.id,
            idempotency_key="reply.send:9201",
            payload=payload,
            payload_hash=ApprovalService._hash_payload(payload),
        )
        session.add(approval)
        await session.commit()

        reviewed = await ApprovalService(session).review(
            request_id=approval.id,
            telegram_user_id=7201,
            approve=True,
        )
        outbox_id = reviewed.execution_result["outbox_id"]

    requests = []

    def telegram_handler(request):
        requests.append(request)
        return httpx.Response(
            200,
            json={"ok": True, "result": {"message_id": 456, "date": 1796256000}},
        )

    telegram = TelegramClient(
        "test-token", transport=httpx.MockTransport(telegram_handler)
    )
    dispatcher = OutboundMessageDispatcher(database=database, telegram=telegram)
    try:
        assert await dispatcher.dispatch(outbox_id) == "sent"
        assert await dispatcher.dispatch(outbox_id) == "sent"
        assert len(requests) == 1
        assert requests[0].url.path.endswith("/sendMessage")
        async with database.sessions() as session:
            outbox = await session.get(OutboundMessage, outbox_id)
            draft = await session.get(ReplyDraft, approval.reply_draft_id)
            request = await session.get(ApprovalRequest, approval.id)
            sent_message = await session.scalar(
                select(Message).where(Message.direction == "outbound")
            )
            assert outbox.status == "sent"
            assert outbox.telegram_message_id == "456"
            assert draft.status == "sent"
            assert draft.sent_message_id == "456"
            assert request.status == "executed"
            assert sent_message.text == draft.body
    finally:
        await database.close()


@pytest.mark.asyncio
async def test_outbox_marks_ambiguous_delivery_unknown_without_retry():
    import httpx

    from app.db.database import Database
    from app.integrations.telegram import TelegramClient
    from app.services.outbound_dispatcher import OutboundMessageDispatcher

    database = Database("sqlite+aiosqlite:///:memory:")
    await database.initialize()
    now = datetime.now(UTC)
    async with database.sessions() as session:
        conversation = Conversation(
            id=str(uuid4()),
            channel="telegram",
            external_chat_id="12002",
            status="open",
            qualification_state={},
            updated_at=now,
        )
        staff = StaffMember(
            id=str(uuid4()),
            telegram_user_id=7202,
            display_name="Marketing reviewer",
            role="marketing",
            is_active=True,
        )
        session.add_all([conversation, staff])
        await session.flush()
        draft = ReplyDraft(
            id=str(uuid4()),
            conversation_id=conversation.id,
            source_update_id="9202",
            body="Approved message",
            status="pending",
            conversation_updated_at=now,
        )
        session.add(draft)
        await session.flush()
        payload = {
            "draft_id": draft.id,
            "conversation_id": conversation.id,
            "source_update_id": "9202",
            "body": draft.body,
            "conversation_updated_at": now.isoformat(),
        }
        approval = ApprovalRequest(
            id=str(uuid4()),
            action_type="reply.send",
            status="pending",
            target_type="reply_draft",
            target_id=draft.id,
            conversation_id=conversation.id,
            reply_draft_id=draft.id,
            idempotency_key="reply.send:9202",
            payload=payload,
            payload_hash=ApprovalService._hash_payload(payload),
        )
        session.add(approval)
        await session.commit()
        reviewed = await ApprovalService(session).review(
            request_id=approval.id,
            telegram_user_id=7202,
            approve=True,
        )
        outbox_id = reviewed.execution_result["outbox_id"]

    attempts = []

    def timeout_handler(request):
        attempts.append(request)
        raise httpx.ReadTimeout("response lost after request")

    telegram = TelegramClient(
        "test-token", transport=httpx.MockTransport(timeout_handler)
    )
    dispatcher = OutboundMessageDispatcher(database=database, telegram=telegram)
    try:
        assert await dispatcher.dispatch(outbox_id) == "unknown"
        assert await dispatcher.dispatch(outbox_id) == "unknown"
        assert len(attempts) == 1
        async with database.sessions() as session:
            outbox = await session.get(OutboundMessage, outbox_id)
            approval = await session.get(ApprovalRequest, approval.id)
            assert outbox.status == "unknown"
            assert approval.status == "approved"
    finally:
        await database.close()


@pytest.mark.asyncio
async def test_outbox_cancels_approved_reply_if_customer_writes_again():
    import httpx

    from app.db.database import Database
    from app.integrations.telegram import TelegramClient, TelegramUpdate
    from app.db.repository import ConversationRepository
    from app.services.outbound_dispatcher import OutboundMessageDispatcher

    database = Database("sqlite+aiosqlite:///:memory:")
    await database.initialize()
    now = datetime.now(UTC)
    async with database.sessions() as session:
        conversation = Conversation(
            id=str(uuid4()),
            channel="telegram",
            external_chat_id="88",
            status="open",
            qualification_state={},
            updated_at=now,
        )
        staff = StaffMember(
            id=str(uuid4()),
            telegram_user_id=7288,
            display_name="Sales reviewer",
            role="sales",
            is_active=True,
        )
        session.add_all([conversation, staff])
        await session.flush()
        draft = ReplyDraft(
            id=str(uuid4()),
            conversation_id=conversation.id,
            source_update_id="9288",
            body="Earlier answer",
            status="pending",
            conversation_updated_at=now,
        )
        session.add(draft)
        await session.flush()
        payload = {
            "draft_id": draft.id,
            "conversation_id": conversation.id,
            "source_update_id": "9288",
            "body": draft.body,
            "conversation_updated_at": now.isoformat(),
        }
        approval = ApprovalRequest(
            id=str(uuid4()),
            action_type="reply.send",
            status="pending",
            target_type="reply_draft",
            target_id=draft.id,
            conversation_id=conversation.id,
            reply_draft_id=draft.id,
            idempotency_key="reply.send:9288",
            payload=payload,
            payload_hash=ApprovalService._hash_payload(payload),
        )
        session.add(approval)
        await session.commit()
        reviewed = await ApprovalService(session).review(
            request_id=approval.id,
            telegram_user_id=7288,
            approve=True,
        )
        outbox_id = reviewed.execution_result["outbox_id"]

    newer_update = TelegramUpdate.model_validate(
        {
            "update_id": 9289,
            "message": {
                "message_id": 9289,
                "date": 1796256060,
                "from": {"id": 88, "first_name": "Customer"},
                "chat": {"id": 88, "type": "private"},
                "text": "Actually, I have one more question.",
            },
        }
    )
    async with database.sessions() as session:
        await ConversationRepository(session).record_telegram_update(newer_update)

    attempts = []
    telegram = TelegramClient(
        "test-token",
        transport=httpx.MockTransport(
            lambda request: (
                attempts.append(request)
                or httpx.Response(200, json={"ok": True, "result": {"message_id": 88}})
            )
        ),
    )
    dispatcher = OutboundMessageDispatcher(database=database, telegram=telegram)
    try:
        assert await dispatcher.dispatch(outbox_id) == "cancelled"
        assert attempts == []
        async with database.sessions() as session:
            draft = await session.get(ReplyDraft, approval.reply_draft_id)
            request = await session.get(ApprovalRequest, approval.id)
            outbox = await session.get(OutboundMessage, outbox_id)
            assert draft.status == "stale"
            assert request.status == "stale"
            assert outbox.status == "cancelled"
    finally:
        await database.close()

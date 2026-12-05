from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy import select

from app.agent.schemas import QualificationExtraction
from app.agent.service import LeadQualificationAgent
from app.agent.telegram_processor import TelegramConversationProcessor
from app.db.database import Database
from app.db.models import (
    ApprovalRequest,
    Conversation,
    Lead,
    Message,
    OutboundMessage,
    ReplyDraft,
    TelegramUpdatePayload,
    TelegramUpdateProcessing,
)
from app.db.repository import ConversationRepository
from app.integrations.telegram import TelegramClient, TelegramUpdate


class FakeProvider:
    async def extract(self, *, message, previous_state):
        return QualificationExtraction(
            service_interest="social media marketing",
            intent="researching",
            summary="Interested in marketing services",
        )


def make_update(update_id: int = 777) -> TelegramUpdate:
    return TelegramUpdate.model_validate(
        {
            "update_id": update_id,
            "message": {
                "message_id": 31,
                "date": 1796256000,
                "from": {"id": 88, "first_name": "Nia"},
                "chat": {"id": 88, "type": "private"},
                "text": "I need social media marketing",
            },
        }
    )


@pytest.mark.asyncio
async def test_processor_autonomously_sends_customer_reply_without_approval():
    database = Database("sqlite+aiosqlite:///:memory:")
    await database.initialize()
    update = make_update()
    async with database.sessions() as session:
        await ConversationRepository(session).record_telegram_update(update)

    requests = []

    def telegram_handler(request):
        requests.append(request)
        return httpx.Response(
            200,
            json={
                "ok": True,
                "result": {
                    "message_id": 901,
                    "chat": {"id": 88},
                    "text": "What is your name?",
                },
            },
        )

    client = TelegramClient("test-token", transport=httpx.MockTransport(telegram_handler))
    agent = LeadQualificationAgent(FakeProvider())
    processor = TelegramConversationProcessor(
        database=database, agent=agent, telegram=client, allowed_user_id=88
    )

    try:
        reply = await processor.process_update(str(update.update_id))
        assert reply == "What name or phone number should our team use to reach you?"
        assert await processor.process_update(str(update.update_id)) is None
        assert len(requests) == 1
        async with database.sessions() as session:
            conversation = await session.scalar(select(Conversation))
            assert conversation.qualification_state["service_interest"] == "social media marketing"
            messages = (await session.scalars(select(Message))).all()
            assert len(messages) == 2
            assert [item.direction for item in messages].count("outbound") == 1
            draft = await session.scalar(select(ReplyDraft))
            assert draft.status == "sent"
            assert draft.body == reply
            assert await session.scalar(select(ApprovalRequest.id)) is None
            outbox = await session.scalar(select(OutboundMessage))
            assert outbox.status == "sent"
            assert outbox.approval_request_id is None
            receipt = await session.get(TelegramUpdateProcessing, "777")
            assert receipt.status == "processed"
            assert await session.get(TelegramUpdatePayload, "777") is None
            assert receipt.attempt_count == 1
            assert receipt.processed_at is not None
    finally:
        await database.close()


@pytest.mark.asyncio
async def test_worker_recovers_queued_reply_after_processing_commit():
    database = Database("sqlite+aiosqlite:///:memory:")
    await database.initialize()
    update = make_update(7771)
    async with database.sessions() as session:
        await ConversationRepository(session).record_telegram_update(update)
        conversation = await ConversationRepository(session).get_telegram_conversation("88")
        await ConversationRepository(session).save_agent_turn(
            conversation_id=conversation.id,
            update_id=str(update.update_id),
            qualification_state={"status": "in_progress", "service_interest": "marketing"},
            reply="Hello, I can help with your marketing enquiry.",
        )

    sent = []

    def telegram_handler(request):
        sent.append(request)
        return httpx.Response(
            200,
            json={"ok": True, "result": {"message_id": 9901, "chat": {"id": 88}}},
        )

    processor = TelegramConversationProcessor(
        database=database,
        agent=LeadQualificationAgent(FakeProvider()),
        telegram=TelegramClient("test-token", transport=httpx.MockTransport(telegram_handler)),
        allowed_user_id=88,
    )
    try:
        assert await processor.process_update(str(update.update_id)) is None
        outcomes = await processor.dispatch_pending_outbox()
        assert outcomes == ["sent"]
        assert len(sent) == 1
        async with database.sessions() as session:
            draft = await session.scalar(select(ReplyDraft))
            outbox = await session.scalar(select(OutboundMessage))
            assert draft.status == "sent"
            assert outbox.status == "sent"
            assert outbox.approval_request_id is None
    finally:
        await database.close()


@pytest.mark.asyncio
async def test_update_claim_is_exclusive_and_failed_work_can_retry():
    database = Database("sqlite+aiosqlite:///:memory:")
    await database.initialize()
    async with database.sessions() as session:
        repository = ConversationRepository(session)
        await repository.record_telegram_update(make_update(778))
    try:
        async with database.sessions() as session:
            repository = ConversationRepository(session)
            assert await repository.claim_update("778") is True
        async with database.sessions() as session:
            repository = ConversationRepository(session)
            assert await repository.claim_update("778") is False
            await repository.mark_update_failed("778", "temporary provider failure")
        async with database.sessions() as session:
            repository = ConversationRepository(session)
            assert await repository.claim_update("778") is False
            state = await session.get(TelegramUpdateProcessing, "778")
            state.claimed_at = datetime.now(UTC) - timedelta(seconds=1)
            await session.commit()
            assert await repository.claim_update("778") is True
            state = await session.get(TelegramUpdateProcessing, "778")
            await session.refresh(state)
            assert state.attempt_count == 2
            assert state.status == "processing"
            assert state.last_error is None
    finally:
        await database.close()


@pytest.mark.asyncio
async def test_processor_ignores_non_private_and_bot_messages():
    database = Database("sqlite+aiosqlite:///:memory:")
    await database.initialize()
    client = TelegramClient(
        "test-token",
        transport=httpx.MockTransport(
            lambda request: httpx.Response(
                200, json={"ok": True, "result": {"message_id": 1}}
            )
        ),
    )
    processor = TelegramConversationProcessor(
        database=database,
        agent=LeadQualificationAgent(FakeProvider()),
        telegram=client,
        allowed_user_id=88,
    )
    group = TelegramUpdate.model_validate(
        {
            "update_id": 1,
            "message": {
                "message_id": 1,
                "date": 1,
                "from": {"id": 1},
                "chat": {"id": -1, "type": "group"},
                "text": "hello",
            },
        }
    )
    bot_message = TelegramUpdate.model_validate(
        {
            "update_id": 2,
            "message": {
                "message_id": 2,
                "date": 1,
                "from": {"id": 2, "is_bot": True},
                "chat": {"id": 2, "type": "private"},
                "text": "hello",
            },
        }
    )
    unauthorized = TelegramUpdate.model_validate(
        {
            "update_id": 3,
            "message": {
                "message_id": 3,
                "date": 1,
                "from": {"id": 999, "first_name": "Not allowed"},
                "chat": {"id": 999, "type": "private"},
                "text": "please qualify me",
            },
        }
    )
    try:
        assert await processor.process(group) is None
        assert await processor.process(bot_message) is None
        assert await processor.process(unauthorized) is None
    finally:
        await database.close()


class QualifiedProvider:
    async def extract(self, *, message, previous_state):
        return QualificationExtraction(
            contact_name="Nia",
            service_interest="social media marketing",
            timeline="this month",
            intent="buying",
            summary="Wants social media marketing this month",
            confidence=0.94,
        )


@pytest.mark.asyncio
async def test_qualified_conversation_creates_lead_approval_proposal_before_handoff():
    database = Database("sqlite+aiosqlite:///:memory:")
    await database.initialize()
    update = make_update(779)
    async with database.sessions() as session:
        await ConversationRepository(session).record_telegram_update(update)
    client = TelegramClient(
        "test-token",
        transport=httpx.MockTransport(
            lambda request: httpx.Response(500, json={"ok": False})
        ),
    )
    processor = TelegramConversationProcessor(
        database=database,
        agent=LeadQualificationAgent(QualifiedProvider()),
        telegram=client,
        allowed_user_id=88,
    )
    try:
        await processor.process_update(str(update.update_id))
        async with database.sessions() as session:
            lead = await session.scalar(select(Lead))
            requests = (await session.scalars(select(ApprovalRequest))).all()
            assert lead is None
            assert len(requests) == 1
            assert requests[0].action_type == "lead.create"
            assert requests[0].status == "pending"
            assert requests[0].conversation_id is not None
            assert requests[0].payload["contact_name"] == "Nia"
            assert requests[0].payload["service_interest"] == "social media marketing"
            assert requests[0].payload["intent"] == "buying"
            draft = await session.scalar(select(ReplyDraft))
            assert draft is not None
            assert draft.status == "failed"
    finally:
        await database.close()


@pytest.mark.asyncio
async def test_qualified_lead_proposals_are_idempotent_and_stale_when_facts_change():
    database = Database("sqlite+aiosqlite:///:memory:")
    await database.initialize()
    async with database.sessions() as session:
        repository = ConversationRepository(session)
        await repository.record_telegram_update(make_update(783))
        conversation = await repository.get_telegram_conversation("88")
        state = {
            "status": "qualified",
            "contact_name": "Nia",
            "service_interest": "social media marketing",
            "budget_range": "KES 20,000-40,000",
            "timeline": "this month",
            "intent": "buying",
            "summary": "Wants social media marketing this month",
            "confidence": 0.94,
        }
        await repository.save_agent_turn(
            conversation_id=conversation.id,
            update_id="783",
            qualification_state=state,
            reply="Thanks. Our team will review your enquiry.",
        )
        changed_state = {**state, "budget_range": "KES 40,000-60,000"}
        await repository.save_agent_turn(
            conversation_id=conversation.id,
            update_id="784",
            qualification_state=changed_state,
            reply="Thanks for clarifying your budget.",
        )
        await repository.save_agent_turn(
            conversation_id=conversation.id,
            update_id="785",
            qualification_state=changed_state,
            reply="I have your updated details.",
        )
        proposals = (
            await session.scalars(
                select(ApprovalRequest)
                .where(ApprovalRequest.action_type == "lead.create")
                .order_by(ApprovalRequest.created_at.asc())
            )
        ).all()
        assert len(proposals) == 2
        assert [item.status for item in proposals].count("stale") == 1
        assert [item.status for item in proposals].count("pending") == 1
        assert proposals[0].payload_hash != proposals[1].payload_hash
        assert await session.scalar(select(Lead)) is None
    await database.close()


@pytest.mark.asyncio
async def test_new_customer_turn_marks_previous_reply_draft_stale():
    database = Database("sqlite+aiosqlite:///:memory:")
    await database.initialize()
    first = make_update(780)
    second = make_update(781)
    second = TelegramUpdate.model_validate(
        {
            "update_id": 781,
            "message": {
                "message_id": 32,
                "date": 1796256060,
                "from": {"id": 88, "first_name": "Nia"},
                "chat": {"id": 88, "type": "private"},
                "text": "Can you tell me about pricing?",
            },
        }
    )
    async with database.sessions() as session:
        repository = ConversationRepository(session)
        await repository.record_telegram_update(first)
        await repository.record_telegram_update(second)
    message_ids = iter([1001, 1002])
    client = TelegramClient(
        "test-token",
        transport=httpx.MockTransport(
            lambda request: httpx.Response(
                200,
                json={"ok": True, "result": {"message_id": next(message_ids)}},
            )
        ),
    )
    processor = TelegramConversationProcessor(
        database=database,
        agent=LeadQualificationAgent(FakeProvider()),
        telegram=client,
        allowed_user_id=88,
    )
    try:
        await processor.process_update("780")
        await processor.process_update("781")
        async with database.sessions() as session:
            drafts = (
                await session.scalars(
                    select(ReplyDraft).order_by(ReplyDraft.source_update_id)
                )
            ).all()
            assert [draft.status for draft in drafts] == ["sent", "sent"]
            approvals = (await session.scalars(select(ApprovalRequest))).all()
            assert approvals == []
            outboxes = (await session.scalars(select(OutboundMessage))).all()
            assert len(outboxes) == 2
            assert all(item.status == "sent" for item in outboxes)
    finally:
        await database.close()


@pytest.mark.asyncio
async def test_provisioned_staff_uses_telegram_inbox_without_customer_conversation():
    from uuid import uuid4

    from app.db.models import StaffMember

    database = Database("sqlite+aiosqlite:///:memory:")
    await database.initialize()
    staff_update = TelegramUpdate.model_validate(
        {
            "update_id": 9901,
            "message": {
                "message_id": 91,
                "date": 1796256000,
                "from": {"id": 990, "first_name": "PBM Staff"},
                "chat": {"id": 990, "type": "private"},
                "text": "/inbox",
            },
        }
    )
    requests = []

    def telegram_handler(request):
        requests.append(request)
        return httpx.Response(
            200,
            json={
                "ok": True,
                "result": {
                    "message_id": 902,
                    "chat": {"id": 990},
                    "text": "Your approval inbox is clear.",
                },
            },
        )

    client = TelegramClient(
        "test-token", transport=httpx.MockTransport(telegram_handler)
    )
    async with database.sessions() as session:
        session.add(
            StaffMember(
                id=str(uuid4()),
                telegram_user_id=990,
                display_name="PBM Staff",
                role="sales",
                is_active=True,
            )
        )
        await session.commit()
        await ConversationRepository(session).record_telegram_update(staff_update)

    processor = TelegramConversationProcessor(
        database=database,
        agent=LeadQualificationAgent(FakeProvider()),
        telegram=client,
        allowed_user_id=88,
    )
    try:
        reply = await processor.process_update("9901")
        assert reply == "Your approval inbox is clear. No pending requests."
        assert len(requests) == 1
        async with database.sessions() as session:
            assert await session.scalar(select(Conversation.id)) is None
            state = await session.get(TelegramUpdateProcessing, "9901")
            assert state.status == "processed"
            assert await session.get(TelegramUpdatePayload, "9901") is None
    finally:
        await database.close()


@pytest.mark.asyncio
async def test_staff_approval_command_dispatches_customer_reply_once():
    import json
    from datetime import UTC, datetime
    from uuid import uuid4

    from app.db.models import ApprovalRequest, OutboundMessage, ReplyDraft, StaffMember
    from app.services.approval_service import ApprovalService

    database = Database("sqlite+aiosqlite:///:memory:")
    await database.initialize()
    now = datetime.now(UTC)
    customer_conversation_id = str(uuid4())
    staff_telegram_id = 991
    async with database.sessions() as session:
        conversation = Conversation(
            id=customer_conversation_id,
            channel="telegram",
            external_chat_id="1234",
            status="open",
            qualification_state={},
            updated_at=now,
        )
        staff = StaffMember(
            id=str(uuid4()),
            telegram_user_id=staff_telegram_id,
            display_name="PBM Sales",
            role="sales",
            is_active=True,
        )
        session.add_all([conversation, staff])
        await session.flush()
        draft = ReplyDraft(
            id=str(uuid4()),
            conversation_id=conversation.id,
            source_update_id="9301",
            body="Thanks for your interest. Our team will contact you today.",
            status="pending",
            conversation_updated_at=now,
        )
        session.add(draft)
        await session.flush()
        payload = {
            "draft_id": draft.id,
            "conversation_id": conversation.id,
            "source_update_id": "9301",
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
            idempotency_key="reply.send:9301",
            payload=payload,
            payload_hash=ApprovalService._hash_payload(payload),
        )
        session.add(approval)
        await session.commit()

    staff_update = TelegramUpdate.model_validate(
        {
            "update_id": 9302,
            "message": {
                "message_id": 932,
                "date": 1796256000,
                "from": {"id": staff_telegram_id, "first_name": "PBM Sales"},
                "chat": {"id": staff_telegram_id, "type": "private"},
                "text": f"/approve {approval.id[:8]}",
            },
        }
    )
    requests = []

    def telegram_handler(request):
        requests.append(request)
        return httpx.Response(
            200,
            json={
                "ok": True,
                "result": {"message_id": 500 + len(requests), "date": 1796256000},
            },
        )

    telegram = TelegramClient(
        "test-token", transport=httpx.MockTransport(telegram_handler)
    )
    async with database.sessions() as session:
        await ConversationRepository(session).record_telegram_update(staff_update)

    processor = TelegramConversationProcessor(
        database=database,
        agent=LeadQualificationAgent(FakeProvider()),
        telegram=telegram,
        allowed_user_id=88,
    )
    try:
        response = await processor.process_update("9302")
        assert "Reply approved and sent" in response
        assert len(requests) == 2
        sent_chat_ids = [json.loads(request.content)["chat_id"] for request in requests]
        assert sent_chat_ids == [1234, staff_telegram_id]
        async with database.sessions() as session:
            draft = await session.get(ReplyDraft, approval.reply_draft_id)
            request = await session.get(ApprovalRequest, approval.id)
            outbox = await session.scalar(select(OutboundMessage))
            outbound = await session.scalar(
                select(Message).where(Message.direction == "outbound")
            )
            assert draft.status == "sent"
            assert request.status == "executed"
            assert outbox.status == "sent"
            assert outbound.text == draft.body
            assert await session.scalar(select(Conversation.id).where(
                Conversation.external_chat_id == str(staff_telegram_id)
            )) is None
    finally:
        await database.close()


@pytest.mark.asyncio
async def test_public_customer_mode_processes_non_allowlisted_customer():
    database = Database("sqlite+aiosqlite:///:memory:")
    await database.initialize()
    update = TelegramUpdate.model_validate(
        {
            "update_id": 9921,
            "message": {
                "message_id": 921,
                "date": 1796256000,
                "from": {"id": 9921, "first_name": "Public Customer"},
                "chat": {"id": 9921, "type": "private"},
                "text": "I am looking for marketing support",
            },
        }
    )
    async with database.sessions() as session:
        await ConversationRepository(session).record_telegram_update(update)
    telegram = TelegramClient(
        "test-token",
        transport=httpx.MockTransport(
            lambda request: httpx.Response(
                200, json={"ok": True, "result": {"message_id": 1}}
            )
        ),
    )
    processor = TelegramConversationProcessor(
        database=database,
        agent=LeadQualificationAgent(FakeProvider()),
        telegram=telegram,
        allowed_user_id=None,
        customer_access_mode="public",
    )
    try:
        reply = await processor.process_update(str(update.update_id))
        assert reply is not None
        async with database.sessions() as session:
            conversation = await session.scalar(
                select(Conversation).where(Conversation.external_chat_id == "9921")
            )
            assert conversation is not None
            outbound = await session.scalar(
                select(Message).where(Message.direction == "outbound")
            )
            assert outbound is not None
            outbox = await session.scalar(select(OutboundMessage))
            assert outbox.status == "sent"
            assert outbox.approval_request_id is None
            assert await session.get(TelegramUpdateProcessing, "9921") is not None
    finally:
        await database.close()

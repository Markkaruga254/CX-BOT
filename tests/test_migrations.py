import asyncio
from datetime import UTC, datetime

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import func, inspect, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.config import get_settings
from app.db.models import Base, Conversation, Message


@pytest.mark.asyncio
async def test_alembic_migrations_preserve_existing_telegram_rows(tmp_path, monkeypatch):
    database_url = f"sqlite+aiosqlite:///{tmp_path / 'cxbot.db'}"
    monkeypatch.setenv("DATABASE_URL", database_url)
    get_settings.cache_clear()

    engine = create_async_engine(database_url)
    existing_tables = [
        Base.metadata.tables[name]
        for name in (
            "conversations",
            "messages",
            "telegram_update_receipts",
            "telegram_update_processing",
            "telegram_update_payloads",
        )
    ]
    async with engine.begin() as connection:
        await connection.run_sync(
            lambda sync_connection: Base.metadata.create_all(
                sync_connection, tables=existing_tables, checkfirst=True
            )
        )
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as session:
        conversation = Conversation(
            id="conversation-before-migration",
            channel="telegram",
            external_chat_id="9988",
            status="open",
            qualification_state={"status": "in_progress"},
        )
        session.add(conversation)
        await session.flush()
        session.add(
            Message(
                id="message-before-migration",
                conversation_id=conversation.id,
                external_message_id="77",
                direction="inbound",
                text="Keep this message",
                sent_at=datetime.now(UTC),
            )
        )
        await session.commit()
    await engine.dispose()

    try:
        config = Config("alembic.ini")
        await asyncio.to_thread(command.upgrade, config, "head")

        migrated_engine = create_async_engine(database_url)
        async with migrated_engine.connect() as connection:
            table_names = await connection.run_sync(
                lambda sync_connection: inspect(sync_connection).get_table_names()
            )
        assert {
            "conversations",
            "messages",
            "telegram_update_receipts",
            "telegram_update_processing",
            "telegram_update_payloads",
            "staff_members",
            "campaigns",
            "agency_services",
            "agency_knowledge",
            "leads",
            "opportunities",
            "follow_ups",
            "reply_drafts",
            "approval_requests",
            "outbound_messages",
            "audit_events",
            "alembic_version",
        }.issubset(set(table_names))

        async with migrated_engine.connect() as connection:
            outbound_columns = await connection.run_sync(
                lambda sync_connection: inspect(sync_connection).get_columns("outbound_messages")
            )
            reply_constraints = await connection.run_sync(
                lambda sync_connection: inspect(sync_connection).get_check_constraints(
                    "reply_drafts"
                )
            )
        approval_column = next(
            column for column in outbound_columns if column["name"] == "approval_request_id"
        )
        assert approval_column["nullable"] is True
        assert "queued" in next(
            item["sqltext"] for item in reply_constraints
            if item["name"] == "ck_reply_draft_status"
        )

        async with migrated_engine.connect() as connection:
            conversation_count = await connection.scalar(
                select(func.count()).select_from(Conversation)
            )
            message_count = await connection.scalar(
                select(func.count()).select_from(Message)
            )
        assert conversation_count == 1
        assert message_count == 1
        await migrated_engine.dispose()
    finally:
        get_settings.cache_clear()

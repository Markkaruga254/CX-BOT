"""Adopt the existing conversation schema into Alembic without changing it.

Revision ID: 20261204_00
Revises:
"""
from alembic import op

from app.db.models import Base

revision = "20261204_00"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Existing Supabase tables and rows are preserved. On a fresh local database,
    # create the same foundational tables before applying native CRM migrations.
    names = (
        "conversations",
        "messages",
        "telegram_update_receipts",
        "telegram_update_processing",
        "telegram_update_payloads",
    )
    tables = [Base.metadata.tables[name] for name in names]
    Base.metadata.create_all(bind=op.get_bind(), tables=tables, checkfirst=True)


def downgrade() -> None:
    # These tables predate this migration and contain durable Telegram history.
    # Never drop them as part of a code rollback.
    pass

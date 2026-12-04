"""Allow autonomous Telegram reply delivery without staff approval.

Revision ID: 20261204_02
Revises: 20261204_01
"""
import sqlalchemy as sa
from alembic import op

revision = "20261204_02"
down_revision = "20261204_01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("outbound_messages") as batch:
        batch.alter_column(
            "approval_request_id",
            existing_type=sa.String(36),
            nullable=True,
        )

    with op.batch_alter_table("reply_drafts") as batch:
        batch.drop_constraint("ck_reply_draft_status", type_="check")
        batch.create_check_constraint(
            "ck_reply_draft_status",
            "status IN ('pending', 'approved', 'queued', 'rejected', 'sent', 'failed', 'stale')",
        )


def downgrade() -> None:
    connection = op.get_bind()
    has_autonomous_outbox = connection.execute(
        sa.text("SELECT 1 FROM outbound_messages WHERE approval_request_id IS NULL LIMIT 1")
    ).first()
    if has_autonomous_outbox:
        raise RuntimeError(
            "Cannot downgrade while autonomous outbound messages exist; "
            "their delivery records intentionally have no approval request."
        )

    with op.batch_alter_table("reply_drafts") as batch:
        batch.drop_constraint("ck_reply_draft_status", type_="check")
        batch.create_check_constraint(
            "ck_reply_draft_status",
            "status IN ('pending', 'approved', 'rejected', 'sent', 'failed', 'stale')",
        )

    with op.batch_alter_table("outbound_messages") as batch:
        batch.alter_column(
            "approval_request_id",
            existing_type=sa.String(36),
            nullable=False,
        )

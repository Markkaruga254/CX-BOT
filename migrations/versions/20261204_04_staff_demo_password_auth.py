"""Add per-staff staging demo password hashes and challenge lockout.

Revision ID: 20261204_04
Revises: 20261204_03
"""
import sqlalchemy as sa
from alembic import op

revision = "20261204_04"
down_revision = "20261204_03"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("staff_members", sa.Column("password_hash", sa.String(255), nullable=True))
    op.add_column(
        "staff_login_challenges",
        sa.Column("failed_attempts", sa.Integer(), nullable=False, server_default="0"),
    )


def downgrade() -> None:
    raise RuntimeError(
        "Destructive downgrade is disabled for CX-BOT staff authentication data"
    )

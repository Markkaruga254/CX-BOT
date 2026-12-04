# ruff: noqa: E501
"""Add staff identity, team, session and conversation assignment primitives.

Revision ID: 20261204_03
Revises: 20261204_02
"""
import sqlalchemy as sa
from alembic import op

revision = "20261204_03"
down_revision = "20261204_02"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("staff_members") as batch:
        batch.alter_column("telegram_user_id", existing_type=sa.BigInteger(), nullable=True)
        batch.add_column(sa.Column("email", sa.String(320), nullable=True))
        batch.add_column(sa.Column("auth_user_id", sa.String(36), nullable=True))
        batch.drop_constraint("ck_staff_role", type_="check")
        batch.create_check_constraint(
            "ck_staff_role",
            "role IN ('admin', 'sales_manager', 'sales', 'marketing_manager', "
            "'marketing', 'support_manager', 'support')",
        )
        batch.create_unique_constraint("uq_staff_members_email", ["email"])
        batch.create_unique_constraint("uq_staff_members_auth_user_id", ["auth_user_id"])

    conversation_columns = {
        column["name"] for column in sa.inspect(op.get_bind()).get_columns("conversations")
    }
    if "assigned_to_staff_id" not in conversation_columns:
        op.add_column(
            "conversations",
            sa.Column(
                "assigned_to_staff_id",
                sa.String(36),
                sa.ForeignKey("staff_members.id", ondelete="SET NULL"),
                nullable=True,
            ),
        )
    op.create_index(
        "ix_conversations_assigned_to_staff_id",
        "conversations",
        ["assigned_to_staff_id"],
    )

    op.create_table(
        "staff_teams",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("name", sa.String(80), nullable=False, unique=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_table(
        "staff_team_memberships",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("staff_id", sa.String(36), sa.ForeignKey("staff_members.id", ondelete="CASCADE"), nullable=False),
        sa.Column("team_id", sa.String(36), sa.ForeignKey("staff_teams.id", ondelete="CASCADE"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("staff_id", "team_id", name="uq_staff_team_membership"),
    )
    op.create_index("ix_staff_team_memberships_staff_id", "staff_team_memberships", ["staff_id"])
    op.create_index("ix_staff_team_memberships_team_id", "staff_team_memberships", ["team_id"])

    op.create_table(
        "staff_sessions",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("staff_id", sa.String(36), sa.ForeignKey("staff_members.id", ondelete="CASCADE"), nullable=False),
        sa.Column("token_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True)),
    )
    op.create_index("ix_staff_sessions_staff_id", "staff_sessions", ["staff_id"])

    op.create_table(
        "staff_login_challenges",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("staff_id", sa.String(36), sa.ForeignKey("staff_members.id", ondelete="CASCADE"), nullable=False),
        sa.Column("telegram_user_id", sa.BigInteger(), nullable=False),
        sa.Column("challenge_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("consumed_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_staff_login_challenges_staff_id", "staff_login_challenges", ["staff_id"])
    op.create_index("ix_staff_login_challenges_telegram_user_id", "staff_login_challenges", ["telegram_user_id"])

    op.create_table(
        "conversation_assignment_events",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("conversation_id", sa.String(36), sa.ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("from_staff_id", sa.String(36), sa.ForeignKey("staff_members.id", ondelete="SET NULL")),
        sa.Column("to_staff_id", sa.String(36), sa.ForeignKey("staff_members.id", ondelete="SET NULL")),
        sa.Column("changed_by_staff_id", sa.String(36), sa.ForeignKey("staff_members.id", ondelete="SET NULL")),
        sa.Column("reason", sa.String(255)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index(
        "ix_conversation_assignment_events_conversation_id",
        "conversation_assignment_events",
        ["conversation_id"],
    )

    # All staff identity and assignment records remain backend-only.
    if op.get_bind().dialect.name == "postgresql":
        op.execute("""
            DO $block$
            BEGIN
                IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon')
                   AND EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN
                    REVOKE ALL PRIVILEGES ON TABLE
                        public.staff_teams,
                        public.staff_team_memberships,
                        public.staff_sessions,
                        public.staff_login_challenges,
                        public.conversation_assignment_events
                    FROM anon, authenticated;
                END IF;
            END
            $block$;
        """)


def downgrade() -> None:
    raise RuntimeError(
        "Destructive downgrade is disabled for CX-BOT staff identity and assignment data"
    )

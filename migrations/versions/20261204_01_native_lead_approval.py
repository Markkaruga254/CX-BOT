# ruff: noqa: E501
"""Add native lead management and staff approval foundation.

Revision ID: 20261204_01
Revises:
"""
import sqlalchemy as sa
from alembic import op

revision = "20261204_01"
down_revision = "20261204_00"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "staff_members",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("telegram_user_id", sa.BigInteger(), nullable=False, unique=True),
        sa.Column("display_name", sa.String(255), nullable=False),
        sa.Column("role", sa.String(24), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("role IN ('admin', 'sales', 'marketing')", name="ck_staff_role"),
    )
    op.create_table(
        "campaigns",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("source", sa.String(120)),
        sa.Column("medium", sa.String(120)),
        sa.Column("campaign_code", sa.String(120), nullable=False, unique=True),
        sa.Column("starts_at", sa.DateTime(timezone=True)),
        sa.Column("ends_at", sa.DateTime(timezone=True)),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint(
            "ends_at IS NULL OR starts_at IS NULL OR ends_at >= starts_at",
            name="ck_campaign_date_range",
        ),
    )
    op.create_table(
        "agency_services",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("name", sa.String(255), nullable=False, unique=True),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("target_customer", sa.Text()),
        sa.Column("public_price", sa.Numeric(12, 2)),
        sa.Column("currency", sa.String(3), nullable=False, server_default="KES"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint(
            "public_price IS NULL OR public_price >= 0",
            name="ck_agency_service_public_price",
        ),
    )
    op.create_table(
        "agency_knowledge",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("category", sa.String(120), nullable=False),
        sa.Column("question", sa.Text(), nullable=False),
        sa.Column("answer", sa.Text(), nullable=False),
        sa.Column("source_reference", sa.String(500)),
        sa.Column("verification_status", sa.String(24), nullable=False, server_default="draft"),
        sa.Column("verified_by_staff_id", sa.String(36), sa.ForeignKey("staff_members.id", ondelete="SET NULL")),
        sa.Column("verified_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint(
            "verification_status IN ('draft', 'verified', 'archived')",
            name="ck_agency_knowledge_verification_status",
        ),
    )
    op.create_table(
        "leads",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("conversation_id", sa.String(36), sa.ForeignKey("conversations.id", ondelete="SET NULL"), unique=True),
        sa.Column("contact_name", sa.String(255)),
        sa.Column("business_name", sa.String(255)),
        sa.Column("contact_phone", sa.String(64)),
        sa.Column("contact_email", sa.String(320)),
        sa.Column("service_interest", sa.Text()),
        sa.Column("budget_range", sa.String(120)),
        sa.Column("timeline", sa.String(120)),
        sa.Column("location", sa.String(255)),
        sa.Column("intent", sa.String(24), nullable=False, server_default="other"),
        sa.Column("summary", sa.Text(), nullable=False, server_default=""),
        sa.Column("qualification_confidence", sa.Float(), nullable=False, server_default="0"),
        sa.Column("status", sa.String(24), nullable=False, server_default="new"),
        sa.Column("source_channel", sa.String(32), nullable=False, server_default="telegram"),
        sa.Column("campaign_id", sa.String(36), sa.ForeignKey("campaigns.id", ondelete="SET NULL")),
        sa.Column("assigned_to_staff_id", sa.String(36), sa.ForeignKey("staff_members.id", ondelete="SET NULL")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint(
            "status IN ('new', 'contacted', 'qualified', 'disqualified', 'converted')",
            name="ck_lead_status",
        ),
        sa.CheckConstraint(
            "intent IN ('buying', 'researching', 'support', 'other')",
            name="ck_lead_intent",
        ),
        sa.CheckConstraint(
            "qualification_confidence >= 0 AND qualification_confidence <= 1",
            name="ck_lead_confidence",
        ),
    )
    op.create_index("ix_leads_status_created_at", "leads", ["status", "created_at"])
    op.create_table(
        "opportunities",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("lead_id", sa.String(36), sa.ForeignKey("leads.id", ondelete="CASCADE"), nullable=False),
        sa.Column("title", sa.String(255), nullable=False),
        sa.Column("service_name", sa.String(255)),
        sa.Column("amount", sa.Numeric(12, 2)),
        sa.Column("currency", sa.String(3), nullable=False, server_default="KES"),
        sa.Column("stage", sa.String(24), nullable=False, server_default="discovery"),
        sa.Column("expected_close_at", sa.DateTime(timezone=True)),
        sa.Column("owner_staff_id", sa.String(36), sa.ForeignKey("staff_members.id", ondelete="SET NULL")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint(
            "stage IN ('discovery', 'proposal', 'negotiation', 'won', 'lost')",
            name="ck_opportunity_stage",
        ),
        sa.CheckConstraint(
            "amount IS NULL OR amount >= 0",
            name="ck_opportunity_amount",
        ),
    )
    op.create_index("ix_opportunities_stage_created_at", "opportunities", ["stage", "created_at"])
    op.create_table(
        "follow_ups",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("lead_id", sa.String(36), sa.ForeignKey("leads.id", ondelete="CASCADE"), nullable=False),
        sa.Column("opportunity_id", sa.String(36), sa.ForeignKey("opportunities.id", ondelete="SET NULL")),
        sa.Column("assigned_to_staff_id", sa.String(36), sa.ForeignKey("staff_members.id", ondelete="SET NULL")),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("due_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(24), nullable=False, server_default="pending"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("completed_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint(
            "status IN ('pending', 'completed', 'cancelled')", name="ck_follow_up_status"
        ),
    )
    op.create_index("ix_follow_ups_status_due_at", "follow_ups", ["status", "due_at"])
    op.create_table(
        "reply_drafts",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("conversation_id", sa.String(36), sa.ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("source_update_id", sa.String(64), nullable=False, unique=True),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("status", sa.String(24), nullable=False, server_default="pending"),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("conversation_updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("reviewed_by_staff_id", sa.String(36), sa.ForeignKey("staff_members.id", ondelete="SET NULL")),
        sa.Column("reviewed_at", sa.DateTime(timezone=True)),
        sa.Column("sent_message_id", sa.String(128)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint(
            "status IN ('pending', 'approved', 'rejected', 'sent', 'failed', 'stale')",
            name="ck_reply_draft_status",
        ),
    )
    op.create_index("ix_reply_drafts_conversation_status", "reply_drafts", ["conversation_id", "status"])
    op.create_table(
        "approval_requests",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("action_type", sa.String(40), nullable=False),
        sa.Column("status", sa.String(24), nullable=False, server_default="pending"),
        sa.Column("target_type", sa.String(40), nullable=False),
        sa.Column("target_id", sa.String(36)),
        sa.Column("conversation_id", sa.String(36), sa.ForeignKey("conversations.id", ondelete="SET NULL")),
        sa.Column("reply_draft_id", sa.String(36), sa.ForeignKey("reply_drafts.id", ondelete="SET NULL")),
        sa.Column("idempotency_key", sa.String(180), nullable=False, unique=True),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("payload_hash", sa.String(64), nullable=False),
        sa.Column("requested_by_staff_id", sa.String(36), sa.ForeignKey("staff_members.id", ondelete="SET NULL")),
        sa.Column("reviewed_by_staff_id", sa.String(36), sa.ForeignKey("staff_members.id", ondelete="SET NULL")),
        sa.Column("reviewed_at", sa.DateTime(timezone=True)),
        sa.Column("rejection_reason", sa.Text()),
        sa.Column("executed_at", sa.DateTime(timezone=True)),
        sa.Column("execution_result", sa.JSON()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint(
            "action_type IN ('lead.create', 'lead.update', 'opportunity.create', "
            "'opportunity.update', 'follow_up.create', 'reply.send')",
            name="ck_approval_action_type",
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'approved', 'rejected', 'executed', 'failed', 'stale', 'cancelled')",
            name="ck_approval_status",
        ),
    )
    op.create_index("ix_approval_requests_status_created_at", "approval_requests", ["status", "created_at"])
    op.create_table(
        "outbound_messages",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "conversation_id",
            sa.String(36),
            sa.ForeignKey("conversations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "reply_draft_id",
            sa.String(36),
            sa.ForeignKey("reply_drafts.id", ondelete="CASCADE"),
            nullable=False,
            unique=True,
        ),
        sa.Column(
            "approval_request_id",
            sa.String(36),
            sa.ForeignKey("approval_requests.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("status", sa.String(24), nullable=False, server_default="pending"),
        sa.Column("attempt_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_error", sa.Text()),
        sa.Column("telegram_message_id", sa.String(128)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("sent_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint(
            "status IN ('pending', 'sending', 'sent', 'failed', 'unknown', 'cancelled')",
            name="ck_outbound_message_status",
        ),
    )
    op.create_index(
        "ix_outbound_messages_status_created_at",
        "outbound_messages",
        ["status", "created_at"],
    )
    op.create_table(
        "audit_events",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("actor_type", sa.String(16), nullable=False),
        sa.Column("actor_staff_id", sa.String(36), sa.ForeignKey("staff_members.id", ondelete="SET NULL")),
        sa.Column("action", sa.String(80), nullable=False),
        sa.Column("entity_type", sa.String(40), nullable=False),
        sa.Column("entity_id", sa.String(36)),
        sa.Column("approval_request_id", sa.String(36), sa.ForeignKey("approval_requests.id", ondelete="SET NULL")),
        sa.Column("before_state", sa.JSON()),
        sa.Column("after_state", sa.JSON()),
        sa.Column("metadata", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("actor_type IN ('system', 'staff')", name="ck_audit_actor_type"),
    )
    op.create_index(
        "ix_audit_events_entity_created_at",
        "audit_events",
        ["entity_type", "entity_id", "created_at"],
    )

    # Keep these tables backend-only. New Supabase tables are not Data API
    # exposed by default; revoke browser roles when running inside Supabase.
    if op.get_bind().dialect.name == "postgresql":
        op.execute("""
            DO $block$
            BEGIN
                IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon')
                   AND EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN
                    REVOKE ALL PRIVILEGES ON TABLE
                        public.staff_members,
                        public.campaigns,
                        public.agency_services,
                        public.agency_knowledge,
                        public.leads,
                        public.opportunities,
                        public.follow_ups,
                        public.reply_drafts,
                        public.approval_requests,
                        public.audit_events
                    FROM anon, authenticated;
                END IF;
            END
            $block$;
        """)


def downgrade() -> None:
    raise RuntimeError("Destructive downgrade is disabled for CX-BOT business data")

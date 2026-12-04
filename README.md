# CX-BOT

Conversational customer-experience and lead-intake agent for marketing agencies.

CX-BOT connects customer conversations on Telegram to a verified agency profile. Vertex AI Gemini provides contextual responses and structured lead qualification. The backend persists conversations and qualification state in PostgreSQL; external CRM/ERP integrations are intentionally out of scope for this milestone.

## MVP architecture

- API: Python + FastAPI on Google Cloud Run
- AI: Vertex AI Gemini for contextual responses and structured lead extraction
- Application database: Supabase-hosted PostgreSQL
- Async processing: Google Cloud Tasks
- Secrets: Google Secret Manager
- Channel: Telegram

## Intended customer journey

1. A prospect messages the agency through Telegram.
2. The webhook authenticates and durably stores the update; Cloud Tasks dispatches it to the worker.
3. The agent loads recent conversation history, known qualification facts, active agency services and verified agency knowledge.
4. Gemini drafts a contextual customer response and extracts new lead facts in one structured response.
5. The backend merges facts and persists qualification state with the conversation.
6. The reply is stored as a staff-reviewable draft; it is not sent automatically.
7. A qualified enquiry creates a lead proposal. A native lead record is created only after authorized staff approval.

## Current agent capabilities

- Telegram webhook authentication and durable message persistence.
- Cloud Tasks worker with OIDC verification, atomic processing claims and retries.
- Recent conversation history supplied to Gemini.
- Contextual customer-response drafts and structured fact extraction in one model call.
- Native PostgreSQL lead, opportunity, follow-up, campaign, agency-service and knowledge schema, introduced through reviewed Alembic migrations.
- Staff Telegram inbox, role-checked approvals, exact-payload review, transactional reply outbox and audit events.
- Database-backed verified agency services and knowledge supplied to Gemini at runtime.
- Configurable allowlist/public customer access mode; allowlist remains the safe default.
- Staff CRM operations: lead search/detail, pipeline summary, follow-up list and approval-gated follow-up proposals.
- Staff-managed agency knowledge lifecycle: propose, admin-verify and archive knowledge; only verified facts reach Gemini.
- Bounded Gemini action proposals for opportunities and follow-ups, persisted as approval requests rather than executed directly.
- Multi-turn qualification state that preserves previously known facts.
- Explicit /start and /help welcome handling.
- Configurable AGENCY_PROFILE containing verified agency knowledge.

Read docs/CONVERSATIONAL_AGENT.md for the conversation flow, profile configuration, qualification policy and remaining limitations.

## Agency knowledge configuration

Set AGENCY_PROFILE on the staging service to the approved agency services, target customers, locations, onboarding process, public pricing and working hours. Do not include secrets or private customer data. When the profile lacks an answer, the agent must say it cannot confirm the detail rather than inventing one.

## Qualification policy

An enquiry is considered qualified when service interest, a contact name or phone, a timeline and buying intent are all present. Qualification is stored with the conversation for staff review. A qualified enquiry creates a lead approval proposal; staff approval creates the native lead. Admin/sales staff can inspect leads and pipeline state, propose opportunities and follow-ups for approval, and maintain agency knowledge through an admin verification workflow. Automated reminder delivery and a web CRM dashboard remain future milestones.

## Development

Requirements: Python 3.12+, pip and PostgreSQL for migration testing. SQLite remains supported for isolated unit tests.

    python -m venv .venv
    source .venv/bin/activate
    pip install -r requirements-dev.txt
    cp .env.example .env
    uvicorn app.main:app --reload

Run schema migrations against the configured PostgreSQL database with `alembic upgrade head`. The first migration adopts the existing conversation tables without modifying their rows; the next migration adds the native lead-management tables. Hosted schema changes are never run automatically at application startup.

Run checks with:

    ruff check .
    pytest -q

Never commit .env or real credentials.

## Deployment safety

See docs/STAGING_DEPLOYMENT.md and docs/cloud-tasks-setup.md for the active staging resources and deployment procedure. Keep the agent feature flag disabled until runtime configuration, database access and controlled tests are verified. Production activation requires separate approval.

## Roadmap

The PostgreSQL lead-management foundation, staff Telegram inbox and approved-reply outbox are implemented on the feature branch. Campaign attribution, automated follow-up reminders, staff provisioning UI, CRM dashboard and controlled staging rollout remain subsequent milestones. Do not represent unimplemented capabilities as live until verified.

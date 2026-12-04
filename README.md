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
4. Gemini generates a contextual customer response and extracts qualification facts in one structured response.
5. The backend merges facts, persists conversation state, and queues the reply in a durable outbox.
6. CX-BOT sends the response automatically and records delivery status. No staff approval is required for customer replies.
7. The bot remains a conversational assistant; it does not create CRM records or execute unrelated business actions from customer messages.

## Current agent capabilities

- Telegram webhook authentication and durable message persistence.
- Cloud Tasks worker with OIDC verification, atomic processing claims and retries.
- Recent conversation history supplied to Gemini.
- Autonomous customer replies and structured fact extraction in one model call.
- Durable outbound Telegram delivery with duplicate-send protection and delivery audit events.
- Native PostgreSQL lead, opportunity, follow-up, campaign, agency-service and knowledge schema, introduced through reviewed Alembic migrations.
- Staff-only commands remain access-controlled; customer replies do not enter a staff approval inbox.
- Database-backed verified agency services and knowledge supplied to Gemini at runtime.
- Configurable allowlist/public customer access mode; allowlist remains the safe default.
- Staff CRM operations: lead search/detail, pipeline summary, follow-up list and approval-gated follow-up proposals.
- Staff-managed agency knowledge lifecycle: propose, admin-verify and archive knowledge; only verified facts reach Gemini.
- Customer messages never trigger autonomous CRM writes or unrequested follow-up scheduling.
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

The Telegram conversation engine, Supabase persistence, autonomous reply delivery and staff access controls are implemented. The bot does not depend on a human approving customer replies. Keep business facts grounded in verified agency data and never invent prices, service commitments or policies.

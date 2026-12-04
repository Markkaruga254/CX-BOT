# CX-BOT

Autonomous customer-experience and revenue-operations agent for marketing agencies.

CX-BOT connects customer conversations on Telegram to an agency's ERPNext CRM. Vertex AI Gemini provides contextual conversation and lead understanding; the backend controls and validates every CRM action. ERPNext remains the CRM system of record.

## MVP architecture

- API: Python + FastAPI on Google Cloud Run
- AI: Vertex AI Gemini for contextual responses and structured lead extraction
- CRM: ERPNext through its REST API
- Application state: Supabase-hosted PostgreSQL
- Async processing: Google Cloud Tasks
- Secrets: Google Secret Manager

## Intended customer journey

1. A prospect messages the agency through Telegram.
2. The webhook authenticates and durably stores the update; Cloud Tasks dispatches it to the worker.
3. The agent loads recent conversation history, known qualification facts and the approved agency profile.
4. Gemini answers the customer's actual question and extracts new lead facts in one structured response.
5. The backend merges facts and applies qualification rules.
6. Only a buying-intent conversation with a service interest, contact name or phone, and timeline can create an ERPNext Lead.
7. The agent confirms CRM actions only after the backend reports success.

## Current agent capabilities

- Telegram webhook authentication and durable message persistence.
- Cloud Tasks worker with OIDC verification, atomic processing claims and retries.
- Recent conversation history supplied to Gemini.
- Natural customer-facing responses and structured fact extraction in one model call.
- Multi-turn qualification state that preserves previously known facts.
- Explicit /start and /help welcome handling.
- ERPNext-backed Lead creation with conversation-level idempotency.
- Configurable AGENCY_PROFILE containing verified agency knowledge.

Read docs/CONVERSATIONAL_AGENT.md for the conversation flow, profile configuration, qualification policy and remaining limitations.

## Agency knowledge configuration

Set AGENCY_PROFILE on the staging service to the approved agency services, target customers, locations, onboarding process, public pricing and working hours. Do not include secrets or private customer data. When the profile lacks an answer, the agent must say it cannot confirm the detail rather than inventing one.

## Qualification policy

A Lead is created only when service interest, a contact name or phone, a timeline and buying intent are all present. Research, support and general-information conversations should be answered without forcing qualification.

## Development

Requirements: Python 3.12+ and pip.

    python -m venv .venv
    source .venv/bin/activate
    pip install -r requirements-dev.txt
    cp .env.example .env
    uvicorn app.main:app --reload

Run checks with:

    ruff check .
    pytest -q

Never commit .env or real credentials.

## Deployment safety

See docs/STAGING_DEPLOYMENT.md and docs/cloud-tasks-setup.md for the active staging resources and deployment procedure. Deploy code with the agent feature flag disabled first, verify dependencies and runtime configuration, then run controlled synthetic tests. Production activation requires a separate approval.

## Remaining roadmap

This conversational milestone does not yet provide arbitrary CRM tool calling, CRM search, Opportunity progression, scheduled follow-up execution, campaign attribution, a staff inbox or autonomous sales decisions. These must be implemented as separate controlled workflows; do not present them as currently available.
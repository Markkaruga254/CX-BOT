# CX-BOT

Autonomous customer-experience and revenue-operations agent for marketing agencies.

CX-BOT connects Telegram customer and staff conversations to an agency's ERPNext CRM. Vertex AI powers intent understanding and controlled agent actions; ERPNext remains the CRM system of record.

> **Team handoff:** The staging project is currently paused pending GCP credits / billing restoration. Read [docs/TEAM_HANDOFF.md](docs/TEAM_HANDOFF.md) before making deployment, credential, ERPNext, or agent-activation changes. The agent feature flag must remain disabled until the controlled verification checklist is complete.

## MVP architecture

- **API:** Python + FastAPI on Google Cloud Run
- **AI:** Vertex AI Gemini for structured lead-intake extraction and controlled agent actions
- **CRM:** Existing ERPNext instance through its REST API
- **Application state:** Supabase-hosted PostgreSQL
- **Async work:** Google Cloud Tasks for Telegram processing, follow-ups and retryable operations
- **Secrets:** Google Secret Manager
- **Observability:** Cloud Logging and Monitoring

## Current implementation

- A protected development endpoint at `POST /api/v1/agent/qualify` uses Vertex AI to extract structured lead details and a process-local `MockCRM` test double.
- The Telegram transport layer validates updates and provides an outbound Bot API client.
- Telegram webhook requests are authenticated using Telegram's secret-token header, then stored durably before returning HTTP 202. Duplicate Telegram update IDs are ignored idempotently.
- Private-chat messages are associated with persistent conversations and stored in message history. Group-chat updates are acknowledged but not retained.
- Conversation records include a JSON qualification-state field for the next agent integration milestone. Inbound messages are stored but automated customer replies remain disabled at the current staging pause.
- Telegram webhook processing is handed to Cloud Tasks; the worker validates OIDC and uses an atomic processing claim to avoid concurrent duplicate processing.
- The API initializes the SQLAlchemy schema on startup when `DATABASE_URL` is configured. This `create_all` bootstrap is suitable for the hackathon MVP only; introduce versioned Alembic migrations before production schema evolution.
- ERPNext remains the intended production CRM source of truth. The mock CRM is development-only and resets on restart.

## Engineering principles

- ERPNext is the source of truth for CRM records.
- The model never receives unrestricted ERPNext credentials, SQL access or arbitrary API execution.
- All ERPNext writes are validated, authorized and auditable.
- Tenant ownership is enforced server-side; tenant IDs from customer messages or model arguments are never trusted.
- Secrets are never committed to the repository.
- Follow-up jobs must re-check consent, opt-out, customer replies and lead ownership before sending.
- Start with one agency deployment while keeping tenant boundaries in the data model.

## Local development

Requirements: Python 3.12+ and pip.

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env
# Configure authorized development values in .env.
uvicorn app.main:app --reload
```

The API documentation is available at http://localhost:8000/docs. The deployed staging service currently exposes `/health` and `/ready`; do not assume the `/healthz` or `/readyz` suffixes exist.

Run checks with:

```bash
ruff check .
pytest -q
```

Never commit `.env` or real credentials. Prefer mocks/fixtures for tests; do not point local development at live ERPNext without explicit approval.

## Deployment

The staging deployment uses Cloud Run in `africa-south1`, Supabase PostgreSQL in `eu-west-1`, Cloud Tasks in `asia-south1`, and Vertex AI with location `global`. These services are in separate regions because of product availability and existing setup; do not assume they are colocated.

GCP project ID, ERPNext URL and credentials, Telegram bot token, agent API key, and the selected Gemini model are deployment configuration, not source-code constants.

**Current pause:** GCP billing is disabled / credits unavailable. Do not run deployment or Secret Manager-dependent integration commands until the team confirms billing has been restored. Keep `TELEGRAM_AGENT_ENABLED=false`.

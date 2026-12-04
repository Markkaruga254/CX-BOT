# CX-BOT

Autonomous customer-experience and revenue-operations agent for marketing agencies.

CX-BOT connects Telegram customer and staff conversations to an agency's ERPNext CRM. Vertex AI powers intent understanding and controlled agent actions; ERPNext remains the CRM system of record.

> **Current staging status (4 December 2026):** webhook-only staging is deployed and verified in GCP project `gdp-event-avzbbp`. Automated agent processing remains disabled. Read [the staging deployment record](docs/STAGING_DEPLOYMENT.md) and [the team handoff](docs/TEAM_HANDOFF.md) before changing deployment resources, credentials, ERPNext integration, or agent activation.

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
- Conversation records include a JSON qualification-state field for the next agent integration milestone. Inbound messages are stored but automated customer replies remain disabled in the current staging deployment.
- Telegram processing now has a Cloud Tasks-backed worker with OIDC validation, durable update claims, and retry handling. When explicitly enabled in staging, the worker uses Vertex AI for qualification and the ERPNext-backed CRM adapter for qualified Leads. The queue and worker IAM are not provisioned in the current webhook-only deployment.
- The API initializes the SQLAlchemy schema on startup when `DATABASE_URL` is configured. This `create_all` bootstrap is suitable for the hackathon MVP only; introduce versioned Alembic migrations before production schema evolution.
- ERPNext is the CRM system of record for Telegram qualification when the worker is enabled. The protected `/api/v1/agent/qualify` development endpoint still uses a process-local MockCRM test double and is not the Telegram CRM path.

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

The active webhook-only staging deployment uses:

- Cloud Run: `africa-south1`, service `cxbot-staging`
- GCP project: `gdp-event-avzbbp`
- Supabase PostgreSQL: project `cofevutpmogiccaoqovk`, region `eu-west-1`
- Telegram bot: `@CXBotStaging2026_bot`
- Secret Manager for the database URL, Telegram bot token, and webhook secret

The current service URL, revision, exact runtime settings, verification evidence, security notes and safe rollout sequence are maintained in [docs/STAGING_DEPLOYMENT.md](docs/STAGING_DEPLOYMENT.md).

**Important:** `TELEGRAM_AGENT_ENABLED=false` must remain in place until the staging queue, OIDC service account, runtime IAM, Vertex AI access, and ERPNext secrets are verified. Cloud Tasks processing, Vertex AI qualification, ERPNext writes and automated customer replies are not enabled in the current deployment. Do not treat the presence of those integrations in the repository as evidence that the corresponding cloud resources or runtime permissions have been provisioned. Follow [the Cloud Tasks setup guide](docs/cloud-tasks-setup.md) for the staging prerequisites.

The previous 3 December handoff snapshot refers to the old project `gdp-event-2igbn5`; it is historical and must not be used for new deployment commands or credential lookups.

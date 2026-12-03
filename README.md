# CX-BOT

Autonomous customer-experience and revenue-operations agent for marketing agencies.

CX-BOT connects Telegram customer and staff conversations to an agency's ERPNext CRM. Vertex AI powers intent understanding and controlled agent actions; ERPNext remains the CRM system of record.

## MVP architecture

- **API:** Python + FastAPI on Google Cloud Run
- **AI:** Vertex AI Gemini for structured lead-intake extraction and controlled agent actions
- **CRM:** Existing ERPNext instance through its REST API
- **Application state:** PostgreSQL on Cloud SQL
- **Async work:** Cloud Tasks for follow-ups and retryable operations
- **Secrets:** Google Secret Manager
- **Observability:** Cloud Logging and Monitoring

## Current implementation

- A protected development endpoint at `POST /api/v1/agent/qualify` uses Vertex AI to extract structured lead details and a process-local `MockCRM` test double. It requires `X-Agent-API-Key`, `AGENT_API_KEY`, `GOOGLE_CLOUD_PROJECT`, and `VERTEX_AI_MODEL`.
- The Telegram transport layer validates incoming update payloads and provides a small outbound Bot API client. The webhook verifies Telegram's secret-token header.
- **Telegram updates are not yet passed to the agent.** The webhook currently validates and acknowledges payloads only. Durable conversation storage is the next prerequisite, so process restarts or multiple Cloud Run instances cannot silently lose context.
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

    python -m venv .venv
    source .venv/bin/activate
    pip install -r requirements-dev.txt
    cp .env.example .env
    # Set GOOGLE_CLOUD_PROJECT, VERTEX_AI_MODEL and AGENT_API_KEY in .env.
    uvicorn app.main:app --reload

The health endpoint is available at http://localhost:8000/healthz; API documentation is at http://localhost:8000/docs.

Run checks with `ruff check .` and `pytest -q`. Never commit `.env` or real credentials.

## Deployment

The initial target is one primary GCP region, with Cloud Run, Cloud SQL and Cloud Tasks colocated where supported. The API is globally reachable over HTTPS; the MVP does not deploy duplicate infrastructure worldwide.

GCP project ID, ERPNext URL and credentials, Telegram bot token, agent API key, and the selected Gemini model are deployment configuration, not source-code constants.

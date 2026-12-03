# CX-BOT

Autonomous customer-experience and revenue-operations agent for marketing agencies.

CX-BOT connects Telegram customer and staff conversations to an agency's ERPNext CRM. Vertex AI powers intent understanding and controlled agent actions; ERPNext remains the CRM system of record.

## MVP architecture

- **API:** Python + FastAPI on Google Cloud Run
- **AI:** Vertex AI Gemini for structured lead-intake extraction and controlled tool selection
- **CRM:** Existing ERPNext instance through its REST API
- **Application state:** PostgreSQL on Cloud SQL
- **Async work:** Cloud Tasks for follow-ups and retryable operations
- **Secrets:** Google Secret Manager
- **Observability:** Cloud Logging and Monitoring

## Current implementation

The lead-qualification milestone adds a typed extraction schema, a Vertex AI Gemini provider, an orchestration service, and an in-memory CRM test double. The agent merges facts across turns, asks for the next missing qualification detail, and creates a mock lead only when service interest, a contact method, timeline, and buying intent are present.

The protected development endpoint is POST /api/v1/agent/qualify. It requires the X-Agent-API-Key header, AGENT_API_KEY, Google Cloud project configuration, and a Vertex AI model. The mock CRM is process-local and resets on restart; it is not production storage and is not a substitute for ERPNext.

This milestone is not yet connected to Telegram or ERPNext. The next steps are durable conversation state, controlled CRM operations, and then Telegram message handling.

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

Run checks with ruff check . and pytest -q. The Telegram webhook intentionally returns 503 until a webhook secret is configured. Never commit .env or real credentials.

## Deployment

The initial target is one primary GCP region, with Cloud Run, Cloud SQL and Cloud Tasks colocated where supported. The API is globally reachable over HTTPS; the MVP does not deploy duplicate infrastructure worldwide.

GCP project ID, ERPNext URL and credentials, Telegram bot token, agent API key, and the selected Gemini model are deployment configuration, not source-code constants.

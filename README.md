# CX-BOT

Autonomous customer-experience and revenue-operations agent for marketing agencies.

CX-BOT connects Telegram customer and staff conversations to an agency's ERPNext CRM. Vertex AI powers intent understanding and tool selection; ERPNext remains the CRM system of record.

## MVP architecture

- **API:** Python + FastAPI on Google Cloud Run
- **AI:** Vertex AI Gemini with structured qualification and controlled function calling
- **CRM:** Existing ERPNext instance through its REST API
- **Application state:** PostgreSQL on Cloud SQL
- **Async work:** Cloud Tasks for follow-ups and retryable operations
- **Secrets:** Google Secret Manager
- **Observability:** Cloud Logging and Monitoring

## Current implementation

The qualification-agent milestone adds a Gemini-backed structured extraction model, a qualification service, an in-memory CRM test double, and an API endpoint at /api/v1/agent/qualify. The agent merges newly extracted facts with known details and creates an idempotent mock lead only after all required fields are present.

The mock CRM is a development adapter only. Production startup refuses to use it; ERPNext must be connected before production customer traffic is enabled. Conversation persistence and Telegram message processing are upcoming milestones.

## Qualification fields

A lead is ready for CRM creation when the agent has the customer's name, business name, service interest, budget range, and timeline. The agent asks for missing information rather than inventing it. Campaign IDs are carried through requests for future Telegram campaign attribution.

## Engineering principles

- ERPNext is the source of truth for CRM records.
- The model never receives unrestricted ERPNext credentials, SQL access or arbitrary API execution.
- All ERPNext writes are validated, authorized and auditable.
- Tenant ownership is enforced server-side.
- Secrets are never committed to the repository.
- Follow-up jobs re-check consent, opt-out, customer replies and lead ownership before sending.

## Local development

Requirements: Python 3.12+ and pip.

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env
```

Set GOOGLE_CLOUD_PROJECT and VERTEX_AI_MODEL in .env, then authenticate with Application Default Credentials:

```bash
gcloud auth application-default login
uvicorn app.main:app --reload
```

The health endpoint is at http://localhost:8000/healthz and API documentation is at http://localhost:8000/docs.

Example request:

```bash
curl -X POST http://localhost:8000/api/v1/agent/qualify \
  -H 'Content-Type: application/json' \
  -d '{
    "conversation_id": "demo-001",
    "customer_id": "telegram-123",
    "campaign_id": "november-leads",
    "message": "Hi, I run a small hotel in Nyali and need help with social media marketing."
  }'
```

Run checks with ruff check . and pytest -q. Never commit .env or real credentials.

## Deployment

The initial target is one primary GCP region, with Cloud Run, Cloud SQL and Cloud Tasks colocated where supported. The API is globally reachable over HTTPS; the MVP does not deploy duplicate infrastructure worldwide.

GCP project ID, ERPNext URL and credentials, Telegram bot token, and selected Gemini model are deployment configuration, not source-code constants.

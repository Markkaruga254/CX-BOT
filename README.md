# CX-BOT

Autonomous customer-experience and revenue-operations agent for marketing agencies.

CX-BOT connects Telegram customer and staff conversations to an agency's ERPNext CRM. Vertex AI powers intent understanding and tool selection; ERPNext remains the CRM system of record.

## MVP architecture

- **API:** Python + FastAPI on Google Cloud Run
- **AI:** Vertex AI Gemini with controlled function calling
- **CRM:** Existing ERPNext instance through its REST API
- **Application state:** PostgreSQL on Cloud SQL
- **Async work:** Cloud Tasks for follow-ups and retryable operations
- **Secrets:** Google Secret Manager
- **Observability:** Cloud Logging and Monitoring

## Repository status

The current branch establishes the application foundation: FastAPI health endpoints, a Telegram webhook boundary, typed configuration, a minimal authenticated ERPNext REST client, Docker packaging, and CI checks. Agent orchestration, database persistence, Telegram message processing and Vertex AI tool execution are the next implementation milestones.

## Core MVP workflow

1. Receive Telegram updates through a verified webhook.
2. Resolve the agency, Telegram identity and conversation.
3. Use Gemini to understand the inquiry and select an approved tool.
4. Execute validated ERPNext operations using a restricted integration identity.
5. Persist conversation and execution state.
6. Respond, schedule an eligible follow-up, or hand over to staff.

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
uvicorn app.main:app --reload
```

The health endpoint is available at `http://localhost:8000/healthz`; API documentation is at `http://localhost:8000/docs`.

Run checks:

```bash
ruff check .
pytest -q
```

The Telegram webhook intentionally returns `503` until a webhook secret is configured. Never commit `.env` or real credentials.

## Deployment

The initial target is one primary GCP region, with Cloud Run, Cloud SQL and Cloud Tasks colocated where supported. The API is globally reachable over HTTPS; the MVP does not deploy duplicate infrastructure worldwide.

GCP project ID, ERPNext URL and credentials, Telegram bot token, and the selected Gemini model are deployment configuration, not source-code constants.

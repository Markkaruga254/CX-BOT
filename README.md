# CX-BOT

Autonomous customer-experience and revenue-operations agent for marketing agencies.

CX-BOT connects Telegram customer and staff conversations to an agency's ERPNext CRM. Vertex AI powers intent understanding and controlled agent actions; ERPNext remains the CRM system of record.

## MVP architecture

- **API:** Python + FastAPI on Google Cloud Run
- **AI:** Vertex AI Gemini for structured lead-intake extraction and controlled agent actions
- **CRM:** Existing ERPNext instance through its REST API
- **Application state:** PostgreSQL on Cloud SQL
- **Async work:** Cloud Tasks for Telegram processing, follow-ups and retryable operations
- **Secrets:** Google Secret Manager
- **Observability:** Cloud Logging and Monitoring

## Current implementation

- A protected development endpoint at `POST /api/v1/agent/qualify` uses Vertex AI to extract structured lead details and a process-local `MockCRM` test double.
- The Telegram transport layer validates updates and provides an outbound Bot API client.
- Telegram webhook requests are authenticated using Telegram's secret-token header, then stored durably before returning HTTP 202. Duplicate Telegram update IDs are ignored idempotently.
- Private-chat messages are associated with persistent conversations and stored in message history. Group-chat updates are acknowledged but not retained.
- When `TELEGRAM_AGENT_ENABLED=true`, the webhook enqueues a deterministic Cloud Task and returns without waiting for Gemini. The task carries only the Telegram update ID; the original eligible private-chat payload is stored in PostgreSQL.
- The internal task endpoint verifies the Cloud Tasks OIDC identity token, including its audience and expected service-account email, before processing.
- Workers claim updates atomically. A live claim causes Cloud Tasks to retry rather than acknowledging another worker's in-flight work; failed work can be retried and abandoned work can be reclaimed after its fifteen-minute lease expires.
- Telegram task enqueueing is idempotent by deterministic task name. The Cloud Tasks queue's retry and rate limits must be configured in GCP. Each task has a ten-minute dispatch deadline; set the Cloud Run request timeout to at least ten minutes so the worker can complete or fail cleanly.
- The agent remains disabled by default and startup rejects enabling the current MockCRM-based agent in production. ERPNext-backed processing and production rollout controls are still required before enabling it for customers.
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

    python -m venv .venv
    source .venv/bin/activate
    pip install -r requirements-dev.txt
    cp .env.example .env
    # Configure DATABASE_URL and AGENT_API_KEY for the API.
    uvicorn app.main:app --reload

The health endpoint is available at http://localhost:8000/health; API documentation is at http://localhost:8000/docs. The readiness endpoint is at http://localhost:8000/ready.

Cloud Run reserves some URL paths ending in `z`, including `/healthz`; use the non-`z` routes above for external health checks.

Run checks with `ruff check .` and `pytest -q`. Never commit `.env` or real credentials.

## Cloud Tasks deployment configuration

Set the following values in the Cloud Run service only after creating the queue and service account:

- `TELEGRAM_AGENT_ENABLED=true`
- `CLOUD_TASKS_LOCATION` and `CLOUD_TASKS_QUEUE` to the queue's actual location and name
- `TELEGRAM_TASK_TARGET_URL` to the HTTPS Cloud Run URL ending in `/internal/tasks/telegram`
- `TELEGRAM_TASK_OIDC_AUDIENCE` to the Cloud Run service URL (normally the base service URL, without the route path)
- `TELEGRAM_TASK_SERVICE_ACCOUNT_EMAIL` to a dedicated service account permitted to invoke the Cloud Run service

The Cloud Run runtime service account needs `roles/cloudtasks.enqueuer` and `roles/iam.serviceAccountUser` on the dedicated task identity. The task identity needs `roles/run.invoker` on the Cloud Run service. Confirm the Google-managed Cloud Tasks service agent retains `roles/cloudtasks.serviceAgent` so it can mint OIDC tokens. Because the Telegram webhook is public, the internal task route also verifies the token signature, audience and exact service-account email; do not remove that verification. Configure bounded queue dispatch rate and retry limits in Cloud Tasks. The worker task deadline is ten minutes, so set the Cloud Run request timeout to at least ten minutes.

The Cloud Tasks location is configurable independently of the Cloud Run / Vertex AI location. Confirm the selected queue region is supported by Cloud Tasks before creating it. Do not put service-account keys in environment variables; use Google-managed service-account identity and Application Default Credentials.

## Deployment

The initial target is one primary GCP region, with Cloud Run, Cloud SQL and Cloud Tasks colocated where supported. The API is globally reachable over HTTPS; the MVP does not deploy duplicate infrastructure worldwide.

GCP project ID, ERPNext URL and credentials, Telegram bot token, agent API key, and the selected Gemini model are deployment configuration, not source-code constants.

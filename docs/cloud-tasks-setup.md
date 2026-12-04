# Cloud Tasks setup for CX-BOT staging

This guide covers only the staging Telegram processing infrastructure. The current application uses Supabase PostgreSQL for conversation and qualification state. External CRM/ERP integrations and credential bindings are not part of this milestone.

- GCP project: `gdp-event-avzbbp`
- Cloud Run service: `cxbot-staging`
- Cloud Run region: `africa-south1`
- Service URL: `https://cxbot-staging-975271317752.africa-south1.run.app`
- Runtime service account: `cxbot-runtime@gdp-event-avzbbp.iam.gserviceaccount.com`

Do not use the historical project `gdp-event-2igbn5` or service-account names from the 3 December handoff snapshot.

The staging deployment remains webhook-only. Keep `TELEGRAM_AGENT_ENABLED=false` until queue, IAM, database access and controlled tests are verified.

## 1. Confirm the project and supported task locations

```bash
gcloud config set project gdp-event-avzbbp
gcloud services enable cloudtasks.googleapis.com iam.googleapis.com run.googleapis.com aiplatform.googleapis.com
gcloud tasks locations list --project=gdp-event-avzbbp
```

Choose a location returned by the Cloud Tasks command; do not assume the Cloud Run region is supported by Cloud Tasks.

```bash
export PROJECT_ID=gdp-event-avzbbp
export SERVICE_NAME=cxbot-staging
export RUN_REGION=africa-south1
export RUNTIME_SA=cxbot-runtime@gdp-event-avzbbp.iam.gserviceaccount.com
export TASKS_LOCATION=<supported-location-from-the-command>
export QUEUE_NAME=telegram-inbox
export TASK_INVOKER_SA=cxbot-task-invoker
export TASK_INVOKER_EMAIL="$TASK_INVOKER_SA@$PROJECT_ID.iam.gserviceaccount.com"
export SERVICE_URL=https://cxbot-staging-975271317752.africa-south1.run.app
```

## 2. Verify the queue and task identity

```bash
gcloud tasks queues describe "$QUEUE_NAME" --location="$TASKS_LOCATION" --project="$PROJECT_ID"
gcloud iam service-accounts describe "$TASK_INVOKER_EMAIL" --project="$PROJECT_ID"
```

Only create either resource if the corresponding describe command confirms it is missing. If a queue must be created, use bounded retries and dispatch rates appropriate for the staging workload.

## 3. Verify least-privilege IAM

The Cloud Run runtime identity needs permission to enqueue tasks and impersonate only the dedicated task identity. The task identity needs permission to invoke the staging Cloud Run service. Vertex AI requests use the runtime identity.

Do not grant project-wide Owner/Editor as a workaround, do not create or download service-account keys, and do not make the internal worker route public. The worker must continue validating the OIDC token signature, audience and exact task service-account identity.

## 4. Runtime configuration

Required settings when enabling the staging agent:

- `DATABASE_URL` — Supabase PostgreSQL connection string stored in Secret Manager.
- `TELEGRAM_BOT_TOKEN` — Telegram bot token stored in Secret Manager.
- `TELEGRAM_WEBHOOK_SECRET` — Telegram webhook secret stored in Secret Manager.
- `TELEGRAM_ALLOWED_USER_ID` — approved Telegram test user.
- `GOOGLE_CLOUD_PROJECT` and `VERTEX_AI_MODEL`.
- `CLOUD_TASKS_LOCATION`, `CLOUD_TASKS_QUEUE`, `TELEGRAM_TASK_TARGET_URL`, `TELEGRAM_TASK_SERVICE_ACCOUNT_EMAIL` and `TELEGRAM_TASK_OIDC_AUDIENCE`.

Never paste secret values into chat, source files, shell arguments or command history. The agent feature flag must remain disabled during initial deployment and configuration verification.

## 5. Controlled staging verification

Before enabling the agent, verify:

1. The authenticated Telegram webhook stores an update and returns HTTP 202 with `status=queued`.
2. A deterministic task appears in Cloud Tasks.
3. Cloud Tasks invokes `/internal/tasks/telegram` with the expected OIDC identity.
4. The worker loads the persisted private-chat update and claims it exactly once.
5. Vertex AI returns a structured conversational response.
6. Qualification state is merged and persisted with the conversation.
7. Re-delivery does not process the same Telegram update twice.
8. The Telegram reply and processing result are persisted.

A qualified enquiry is currently represented by conversation qualification state for staff review. This milestone does not create an external CRM record or schedule follow-ups.

The current worker and database do not provide a transactional outbox for Telegram replies. If Telegram accepts a reply but the subsequent database commit fails, a retry may send a duplicate reply. Keep this staging-only and complete outbound delivery reconciliation before production use.

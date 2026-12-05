# CX-BOT Staging Deployment Record

**Last verified:** 4 December 2026  
**Deployed revision:** `83d7459` (`feat/cloud-tasks-telegram-worker`)  
**GCP project:** `gdp-event-avzbbp`  
**Cloud Run region:** `africa-south1`  
**Mode:** webhook ingestion and persistence only

This document records the staging deployment verified on 4 December 2026. The currently deployed service is a webhook-only baseline. Repository work after that revision is not automatically deployed.

## Active resources

| Resource | Current value |
|---|---|
| GCP project ID | `gdp-event-avzbbp` |
| Cloud Run service | `cxbot-staging` |
| Cloud Run URL | https://cxbot-staging-975271317752.africa-south1.run.app |
| Active revision | `cxbot-staging-00002-zr4` |
| Cloud Run region | `africa-south1` |
| Runtime service account | `cxbot-runtime@gdp-event-avzbbp.iam.gserviceaccount.com` |
| Supabase project ref | `cofevutpmogiccaoqovk` |
| Supabase region | `eu-west-1` |
| Telegram bot | `@CXBotStaging2026_bot` |

Cloud Run source deployment created the Artifact Registry repository `cloud-run-source-deploy` in `africa-south1`.

## Runtime configuration

The active service was verified with:

- `APP_ENV=staging`
- `LOG_LEVEL=INFO`
- `TELEGRAM_AGENT_ENABLED=false`
- 1 vCPU, 512 MiB memory
- Minimum instances: 0
- Maximum instances: 3
- Request timeout: 60 seconds
- Public ingress/access for Telegram webhook delivery

The runtime service account has Secret Manager accessor permission on these three secrets only:

- `cxbot-database-url`
- `cxbot-telegram-bot-token`
- `cxbot-telegram-webhook-secret`

Cloud Run injects them as `DATABASE_URL`, `TELEGRAM_BOT_TOKEN` and `TELEGRAM_WEBHOOK_SECRET`. The webhook secret currently references secret version 2; the database URL and bot token reference `latest`.

**Never add secret values, database URLs, tokens or credential output to this document, GitHub, logs or chat.**

## Telegram webhook

The bot's webhook is registered at:

`https://cxbot-staging-975271317752.africa-south1.run.app/api/v1/webhooks/telegram`

Telegram is configured to deliver `message` updates. The webhook authenticates requests using Telegram's `X-Telegram-Bot-Api-Secret-Token` header. The secret value is held in Secret Manager.

## Verified behavior

The following checks passed on 4 December 2026:

| Check | Result |
|---|---|
| Cloud Run source build and deployment | Successful |
| `GET /health` | HTTP 200 |
| `GET /ready` | HTTP 200 |
| `GET /docs` | HTTP 200 |
| Invalid webhook secret | HTTP 401, rejected |
| Authenticated synthetic private message | HTTP 202, stored |
| Supabase receipt, processing state, conversation and message | Independently queried and verified |
| Telegram `setWebhook` | Telegram API returned `ok: true` |
| Real private Telegram message | Independently found in Supabase |

The synthetic test update ID was `1796375535`. A separate real Telegram message was received after webhook registration and verified in Supabase. Its processing state was `pending`, as expected with the agent disabled.

The `/health` and `/ready` routes currently return static responses; they are not database health checks. Database persistence was verified separately by submitting an authenticated update and querying Supabase.

## Source code versus deployed revision

- The deployed Cloud Run revision remains `cxbot-staging-00002-zr4`, built from repository revision `83d7459`.
- The active code direction is Telegram conversation handling, Gemini responses and PostgreSQL-backed conversation/qualification state.
- The deployed revision predates the current conversational-agent and repository cleanup work. Those changes have not been deployed to Cloud Run.
- Keep `TELEGRAM_AGENT_ENABLED=false` during code deployment and configuration verification.

## Deliberately not enabled

This deployment is **not** the autonomous agent rollout.

- `TELEGRAM_AGENT_ENABLED=false` must remain in place.
- No Cloud Tasks queue has been provisioned for the current agent rollout.
- No Vertex AI/Gemini processing is enabled in this deployment.
- No automated Telegram replies or CRM/ERP writes are enabled.
- The worker route is not configured for active processing and should not be invoked as a live worker.

The active application direction does not depend on ERPNext or another external CRM. Qualified enquiries remain represented by conversation qualification state until the native PostgreSQL lead-management workflow is implemented and approved.

## Database and security notes

The five existing Supabase tables are present:

- `conversations`
- `messages`
- `telegram_update_receipts`
- `telegram_update_processing`
- `telegram_update_payloads`

The webhook-only path uses the existing Supabase PostgreSQL database through the Session Pooler connection stored in Secret Manager. No replacement database was created and no table migration was run during this deployment.

**RLS follow-up:** RLS was disabled on all five tables when inspected. Verify the database role used by the deployed backend before enabling RLS. The administrative SQL connection has `BYPASSRLS`, but that alone does not establish which role the Cloud Run application uses.

**Schema follow-up:** application startup currently uses SQLAlchemy `Base.metadata.create_all()`. This is an MVP bootstrap, not a production migration strategy. Introduce and test Alembic migrations before production schema evolution.

## Safe next steps

1. Keep the webhook-only baseline running and keep the agent disabled.
2. Verify the deployed application's database role before changing RLS; do not enable RLS blindly.
3. Complete the native PostgreSQL lead-management schema and migration in a separate reviewed change.
4. Verify Cloud Tasks queue, OIDC identity, runtime IAM and Vertex AI access before enabling the staging worker.
5. Deploy code with `TELEGRAM_AGENT_ENABLED=false`, preserving the current webhook behavior.
6. Run controlled staging tests for update idempotency, qualification-state persistence, retries and outbound delivery.
7. Keep production activation separate. Complete outbound delivery reconciliation and staff approval controls before considering customer-facing automation.

## Rollback and operational caution

To stop Telegram delivery while preserving the service for inspection, remove or replace the Telegram webhook using an authorized Bot API workflow. Do not delete the Cloud Run service, Supabase project, database records or secrets as a first response to an incident.

For application rollback, deploy a known-good revision or route traffic to it using Cloud Run revision controls. Do not rotate credentials or change database schema as an unverified troubleshooting step.


## Vertex AI response reliability (staging)

CX-BOT can use Vertex AI without changing the Telegram webhook, PostgreSQL queue,
conversation processor, or outbound outbox. Keep the provider on `developer_api`
until the GCP project and runtime credentials are configured and tested.

1. Enable the Vertex AI API in the staging GCP project and confirm billing is active.
2. Grant the staging runtime identity `roles/aiplatform.user` on that project.
3. Prefer workload identity / an attached service account (for Cloud Run). If the
   existing Render staging service is retained temporarily, use a protected Render
   Secret File for a service-account credential only if workload identity federation
   is not available; set `GOOGLE_APPLICATION_CREDENTIALS` to that file path. Never
   commit the key or paste it into chat, source files, or ordinary logs.
4. Set `GEMINI_PROVIDER=vertex_ai`, `GOOGLE_CLOUD_PROJECT` to the project ID,
   `GOOGLE_CLOUD_LOCATION=global`, and keep `GEMINI_MODEL` on a model enabled
   for that project.
5. The application uses a 20-second request timeout and two total attempts with
   bounded exponential backoff and jitter. Failed Telegram updates are rescheduled
   in PostgreSQL with exponential delays and a five-attempt ceiling.
6. Verify logs for `gemini_generation_succeeded`,
   `telegram_update_queued`, and `telegram_update_processing_finished`.
   Then test a real staging Telegram message and confirm it is delivered once.

Vertex AI can also return transient 429/5xx responses. Retries reduce transient
failures but do not guarantee availability. Keep the existing provider and staging
deployment available as rollback until the Vertex test passes.

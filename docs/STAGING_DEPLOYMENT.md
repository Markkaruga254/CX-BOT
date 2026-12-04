# CX-BOT Staging Deployment Record

**Last verified:** 4 December 2026  
**Repository revision deployed:** `83d7459` (`feat/cloud-tasks-telegram-worker`)  
**GCP project:** `gdp-event-avzbbp`  
**Cloud Run region:** `africa-south1`  
**Mode:** webhook ingestion and persistence only

This document records the staging deployment and verification performed on 4 December 2026. It supersedes earlier handoff statements that staging was paused in the old GCP project `gdp-event-2igbn5`.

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

The active service is configured with:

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

Cloud Run injects them as `DATABASE_URL`, `TELEGRAM_BOT_TOKEN`, and `TELEGRAM_WEBHOOK_SECRET`. The webhook secret currently references secret version 2; the database URL and bot token reference `latest`.

**Never add secret values, database URLs, tokens, or credential output to this document, GitHub, logs, or chat.**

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

## Deliberately not enabled

This deployment is **not** the autonomous agent rollout.

- `TELEGRAM_AGENT_ENABLED=false` must remain in place.
- No Cloud Tasks queue has been created in the new GCP project for this rollout.
- No Vertex AI/Gemini processing is enabled in this deployment.
- No ERPNext credentials are attached to this Cloud Run service.
- No automated Telegram replies or CRM writes are enabled.
- The worker route is not configured for active processing and should not be invoked as a live worker.

The code contains Cloud Tasks and agent integration paths because this revision is on the existing feature branch/PR stack. Their presence in source does not mean the services are provisioned or active.

## Database and security notes

The five existing Supabase tables are present:

- `conversations`
- `messages`
- `telegram_update_receipts`
- `telegram_update_processing`
- `telegram_update_payloads`

The webhook-only path uses the existing Supabase PostgreSQL database through the Session Pooler connection stored in Secret Manager. No replacement database was created and no table migration was run during this deployment.

**RLS follow-up:** RLS was disabled on all five tables when inspected. Do not blindly enable RLS without first confirming the database role used by the backend and defining an access policy. Review whether any Supabase API grants expose these tables, and document the intended direct-database access model.

**Schema follow-up:** application startup currently uses SQLAlchemy `Base.metadata.create_all()`. This is a hackathon MVP bootstrap, not a production migration strategy. Introduce and test Alembic migrations before production schema evolution.

## Safe next steps

1. Keep the webhook-only baseline running and keep the agent disabled.
2. Review and resolve the Supabase RLS/access-policy question.
3. Review the open PR dependency chains before merging: #6 → #7 → #10 and #8 → #9; PR #2 is the separate qualification-agent branch.
4. Complete retry-safe outbound delivery (transactional outbox/reconciliation) before enabling automated replies.
5. Verify ERPNext schema, company, linked records and permissions without live writes; only then test approved test records.
6. Provision Cloud Tasks and its dedicated invoker identity in the new GCP project only as part of a reviewed worker rollout.
7. Enable Gemini/agent processing only after end-to-end tests and explicit team approval.

## Rollback and operational caution

To stop Telegram delivery while preserving the service for inspection, remove or replace the Telegram webhook using an authorized Bot API workflow. Do not delete the Cloud Run service, Supabase project, database records, or secrets as a first response to an incident.

For application rollback, deploy a known-good revision or route traffic to it using Cloud Run revision controls. Do not rotate credentials or change database schema as an unverified troubleshooting step.

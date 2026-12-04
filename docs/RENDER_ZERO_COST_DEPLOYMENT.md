# Render deployment and controlled production pilot

This runbook deploys the Telegram agent to Render using the existing Supabase database. Keep the previous Google Cloud service available as the rollback target until Render has passed live Telegram verification. Do not run schema migrations as part of this cutover.

## Render web service

Create one Docker web service with:

- Repository: `https://github.com/Markkaruga254/CX-BOT`
- Branch: `feat/render-zero-cost-migration`
- Dockerfile: `./Dockerfile`
- Region: Frankfurt
- Plan: Free
- Health check: `/health`
- Auto-deploy: off until the migration branch is validated

The FastAPI service runs one in-process Telegram worker. Do not create a separate Render background worker; that requires a paid service.

## Environment variables

Set these in the Render service Environment page. Enter secret values directly in Render; never commit them or paste them into logs.

| Key | Value |
| --- | --- |
| `APP_ENV` | `production` |
| `LOG_LEVEL` | `INFO` |
| `TELEGRAM_AGENT_ENABLED` | `true` after health/database checks pass |
| `TELEGRAM_PRODUCTION_ROLLOUT_APPROVED` | `true` only for the approved production pilot |\n| `TELEGRAM_CUSTOMER_ACCESS_MODE` | `public` for customer private chats |
| `TELEGRAM_ALLOWED_USER_ID` | Approved test account's Telegram numeric user ID |
| `GEMINI_MODEL` | `gemini-3.8-flash` |
| `GEMINI_API_KEY` | Secret from Google AI Studio |
| `DATABASE_URL` | Existing Supabase PostgreSQL connection string, with asyncpg driver |
| `TELEGRAM_BOT_TOKEN` | Existing Telegram bot token |
| `TELEGRAM_WEBHOOK_SECRET` | Existing webhook secret |

Keep the existing Supabase project and database. Do not run Alembic migrations during this hosting migration: the native schema is already present and the migration branch does not change it.

## Controlled production pilot cutover

1. Confirm `/health` and `/ready` return HTTP 200 and the database schema check succeeds.
2. Confirm Gemini produces a structured response. The worker's end-to-end test must pass.
3. Set `APP_ENV=production`, `TELEGRAM_AGENT_ENABLED=true`, `TELEGRAM_PRODUCTION_ROLLOUT_APPROVED=true`, and `TELEGRAM_CUSTOMER_ACCESS_MODE=public`; redeploy and wait for a successful live deployment.
4. Verify the worker starts and inspect logs for startup, database, and Gemini errors. Keep the existing Google Cloud service untouched.
5. Switch the Telegram webhook to `https://cx-bot-staging.onrender.com/api/v1/webhooks/telegram`, using the existing webhook secret. Telegram permits one webhook per bot token; this moves delivery from Cloud Run to Render.
6. Send a real test message from a private Telegram account. Verify it is persisted, processed, and creates a pending reply draft plus `reply.send` approval request in Supabase.
7. Confirm the customer receives no automated reply before staff approval. Staff-only commands remain restricted to provisioned staff.
8. If webhook delivery or processing fails, immediately restore the previous Cloud Run webhook URL and verify it with `getWebhookInfo`.

## Free-tier constraints

Render Free web services sleep after inactivity and have limited CPU/RAM. A sleeping service can introduce a cold start when Telegram first calls its webhook. Workspace free-instance hours are shared with other free services. This is suitable for controlled demos, not an always-on production commitment.

The free Gemini Developer API tier may use submitted content to improve Google's products. Use synthetic demo conversations only; do not send confidential PBM customer information without an approved data-processing arrangement.

## Rollback

Keep the previous Google Cloud service and its configuration untouched until the Render test is complete. If staging fails, point Telegram back to the previous webhook URL. Do not delete the old service, secrets, or database records as part of this migration.

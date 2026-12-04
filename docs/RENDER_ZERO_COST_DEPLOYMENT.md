# Render zero-cost staging deployment

This deployment is a staging/demo target. It does not replace the current production source or alter Supabase data.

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
| `APP_ENV` | `staging` |
| `LOG_LEVEL` | `INFO` |
| `TELEGRAM_AGENT_ENABLED` | `false` during initial deployment |
| `TELEGRAM_CUSTOMER_ACCESS_MODE` | `allowlist` |
| `TELEGRAM_ALLOWED_USER_ID` | Approved test account's Telegram numeric user ID |
| `GEMINI_MODEL` | `gemini-3.8-flash` |
| `GEMINI_API_KEY` | Secret from Google AI Studio |
| `DATABASE_URL` | Existing Supabase PostgreSQL connection string, with asyncpg driver |
| `TELEGRAM_BOT_TOKEN` | Existing Telegram bot token |
| `TELEGRAM_WEBHOOK_SECRET` | Existing webhook secret |

Keep the existing Supabase project and database. Do not run Alembic migrations during this hosting migration: the native schema is already present and the migration branch does not change it.

## Enable the agent after smoke tests

1. Confirm `/health` and `/ready` return HTTP 200.
2. Confirm the database connection and required-table check succeed.
3. Confirm the Gemini API key can generate a structured response using synthetic test data.
4. Set `TELEGRAM_AGENT_ENABLED=true` and redeploy.
5. Confirm the service starts its PostgreSQL worker without Google Cloud credentials.
6. Only then change the Telegram webhook to the Render URL, preserving the existing webhook secret.
7. Send a test message from the allowlisted account and verify the update is persisted, processed, and produces a pending reply draft plus `reply.send` approval request.
8. Confirm no customer reply is sent before staff approval.

## Free-tier constraints

Render Free web services sleep after inactivity and have limited CPU/RAM. A sleeping service can introduce a cold start when Telegram first calls its webhook. Workspace free-instance hours are shared with other free services. This is suitable for controlled demos, not an always-on production commitment.

The free Gemini Developer API tier may use submitted content to improve Google's products. Use synthetic demo conversations only; do not send confidential PBM customer information without an approved data-processing arrangement.

## Rollback

Keep the previous Google Cloud service and its configuration untouched until the Render test is complete. If staging fails, point Telegram back to the previous webhook URL. Do not delete the old service, secrets, or database records as part of this migration.

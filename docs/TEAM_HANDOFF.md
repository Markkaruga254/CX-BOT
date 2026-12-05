# CX-BOT — Current Team Handoff

**Updated:** 4 December 2026  
**Repository:** https://github.com/Markkaruga254/CX-BOT  
**Default branch:** `main`  
**Current implementation branch:** `feat/agentic-agency-operations`  
**Status:** PostgreSQL foundation merged; agency operations runtime in implementation; staging agent remains disabled.

This handoff supersedes the older ERPNext/CRM integration notes. CX-BOT is now being rebuilt around Supabase PostgreSQL as its application database and native lead-management system of record.

## Product decisions

- Pilot agency: PBM (Play Book Media).
- Telegram experience: customer and staff workflows are both in scope.
- First-release priority: a reliable demonstration.
- CRM approval policy: every CRM-changing action requires staff approval.
- Customer responses: contextual replies are delivered autonomously; CRM-changing actions remain staff-approval-gated.
- Keep the first release narrow. No arbitrary tool execution, autonomous sales decisions or broad ERP functionality.

## Current architecture

- FastAPI on Google Cloud Run.
- Vertex AI Gemini for contextual conversation and structured qualification.
- Telegram webhook and Google Cloud Tasks for asynchronous processing.
- Supabase PostgreSQL for conversations, leads, opportunities, follow-ups, agency knowledge, approvals and audit history.
- Google Secret Manager for runtime credentials.
- Backend authorization and validation are authoritative; Gemini has no direct database or credential access.

The existing Telegram ingestion, message persistence, contextual agent and Cloud Tasks worker remain in place. Customer replies are delivered autonomously through a durable outbox, with sent/failed/unknown delivery state. Qualified buying enquiries become `lead.create` proposals; no lead row is created before active sales/admin staff approval. Provisioned staff use Telegram `/inbox`, `/approve` and `/reject` commands to review CRM proposals. The operations runtime adds database-backed verified agency context, an explicit public/allowlist customer access policy, CRM lead/pipeline read commands, approval-gated follow-up and opportunity proposals, an admin-controlled agency knowledge lifecycle and bounded model-generated action proposals. The model can propose opportunity/follow-up actions, but the backend stores them as approval requests and never executes model-originated CRM writes directly.

## Repository state

- `main` is the production integration branch.
- Repository cleanup is complete; only `main` remains on the default repository.
- The PostgreSQL lead-management foundation is merged into `main` (PR #19).
- Current operations work is isolated on `feat/agentic-agency-operations`.
- Do not deploy or change production as part of this feature branch.

## Staging resources

The webhook-only deployment was verified on 4 December 2026:

- GCP project: `gdp-event-avzbbp`
- Cloud Run service: `cxbot-staging`
- Region: `africa-south1`
- URL: `https://cxbot-staging-975271317752.africa-south1.run.app`
- Supabase project ref: `cofevutpmogiccaoqovk` (region `eu-west-1`)
- Telegram bot: `@CXBotStaging2026_bot`

The deployed revision is an older webhook-only baseline. It does not include the current conversational-agent or PostgreSQL lead workflow. Keep `TELEGRAM_AGENT_ENABLED=false`.

## Existing database state

The Supabase project already contains these five tables:

- `conversations`
- `messages`
- `telegram_update_receipts`
- `telegram_update_processing`
- `telegram_update_payloads`

Current observed rows: 2 conversations, 33 messages, 19 receipts, 19 processing records and 5 persisted payloads. Preserve all existing rows.

There is no existing Alembic migration history. The new migration chain first adopts the five existing tables with a check-first baseline migration that does not alter existing tables or data, then adds the native business tables.

The eleven new business tables are backend-only. The migration revokes `anon` and `authenticated` privileges where those Supabase roles exist. Do not expose business tables through the Supabase Data API.

**RLS follow-up:** RLS is currently disabled on the five existing public tables. Verify the actual Cloud Run database role before changing their RLS configuration. The administrative SQL connection uses a `BYPASSRLS` role; that alone does not prove which role Cloud Run uses. Do not blindly enable RLS without matching policies.

## New PostgreSQL domain

See [POSTGRES_LEAD_WORKFLOW.md](POSTGRES_LEAD_WORKFLOW.md).

The migration adds staff identities, campaigns, agency services and verified knowledge, leads, opportunities, follow-ups, reply drafts, approval requests, outbound messages and audit events.

Approval rules:

- Admin and sales staff can approve CRM writes.
- Admin, sales and marketing staff can approve customer reply drafts.
- Staff identity is matched by Telegram user ID and must be active.
- Approval binds to a canonical payload hash; changed payloads are marked stale and must be reviewed again.
- A new customer message makes older unreviewed reply drafts stale.
- Approving a lead proposal creates the native lead record and audit event atomically.
- Customer reply drafts and outbox rows are committed together and dispatched autonomously. Delivery records the Telegram message ID; ambiguous delivery is marked `unknown` and must be manually checked before any retry.

## Current staff operations

- `/leads [status]`, `/lead <id>`, `/pipeline`, `/followups`: admin/sales CRM reads.
- `/propose-followup <lead-id> <ISO-8601-with-timezone> | <description>`: creates an approval request, not a follow-up.
- `/propose-opportunity <lead-id> | <title> | <amount> [KES]`: creates an approval request, not an opportunity.
- Gemini can also propose opportunity/follow-up actions when the customer explicitly provides the necessary details; the backend validates and queues these for staff approval.
- `/propose-knowledge <category> | <question> | <answer> | <source>`: saves unverified knowledge as a draft.
- `/knowledge`: shows verified knowledge; admins also see drafts.
- `/verify-knowledge <id>` and `/archive-knowledge <id>`: admin-only knowledge lifecycle actions. Every change is audited.

Customer access is controlled by `TELEGRAM_CUSTOMER_ACCESS_MODE`. The default `allowlist` mode admits only the configured test Telegram user and active staff. `public` mode admits all private customer chats and must only be selected for an explicitly approved pilot after the database, agency knowledge and staff approval workflow are ready.

## Safety rules

- Never commit credentials, database URLs, Telegram tokens or private customer data.
- Do not enable the Telegram agent or change Cloud Run settings without an explicit rollout decision.
- Do not create or update leads, opportunities or follow-ups without the required staff approval. Customer replies may be delivered autonomously using verified agency context.
- Do not drop, recreate or truncate the existing conversation tables.
- Apply hosted schema changes only through a reviewed Alembic migration command, not application startup.
- Production activation requires separate approval.

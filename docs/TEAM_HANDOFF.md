# CX-BOT — Current Team Handoff

**Updated:** 4 December 2026  
**Repository:** https://github.com/Markkaruga254/CX-BOT  
**Status:** PostgreSQL-first rebuild in progress; staging agent remains disabled.

This is the current handoff. Older ERP/CRM integration notes and setup procedures have been superseded. Do not follow historical external-CRM instructions or reuse old credentials.

## Product decisions

- Pilot agency: PBM (Play Book Media).
- Telegram experience: customer and staff workflows are both in scope.
- First-release priority: a reliable demonstration.
- CRM approval policy: all CRM-changing actions require staff approval.
- Customer responses: draft-first; do not send unreviewed customer-facing messages as autonomous actions.
- Keep the first release narrow. Do not add arbitrary tool execution, autonomous sales decisions or broad ERP functionality.

## Current architecture

- FastAPI application on Cloud Run.
- Vertex AI Gemini for contextual conversation and structured lead qualification.
- Telegram webhook and Cloud Tasks for asynchronous processing.
- Supabase PostgreSQL as the application database and intended native lead-management system of record.
- Google Secret Manager for runtime credentials.
- Backend authorization and validation remain authoritative; the model does not receive arbitrary database or credential access.

The current repository work preserves Telegram ingestion, conversation history, Gemini responses and qualification state. Qualified enquiries are stored as conversation qualification state for staff review. A standalone lead-management schema and approval workflow are not yet implemented.

## Repository workflow

- Default branch: `main`.
- Conversational-agent work: PR #17, branch `feat/conversational-revenue-agent`.
- ERP/CRM cleanup: PR #18, branch `chore/remove-erpnext-integration`, stacked on the conversational-agent branch.
- Review and merge PR #18 into its base branch before completing PR #17.
- Do not push directly to `main`, merge without review, or deploy automatically as part of code cleanup.

## Staging resources

The webhook-only deployment was verified on 4 December 2026:

- GCP project: `gdp-event-avzbbp`
- Cloud Run service: `cxbot-staging`
- Region: `africa-south1`
- URL: `https://cxbot-staging-975271317752.africa-south1.run.app`
- Supabase project ref: `cofevutpmogiccaoqovk` (region `eu-west-1`)
- Telegram bot: `@CXBotStaging2026_bot`

The deployed revision is a webhook-only baseline. It is not the latest conversational-agent code. Keep `TELEGRAM_AGENT_ENABLED=false` until runtime configuration, database security and controlled tests are verified.

## Database state and security

The existing Supabase project already contains:

- `conversations`
- `messages`
- `telegram_update_receipts`
- `telegram_update_processing`
- `telegram_update_payloads`

Existing conversation/message data must be preserved. Do not create a replacement database or perform destructive schema changes.

RLS is disabled on these five public tables. The administrative SQL connection uses a role with `BYPASSRLS`, but the Cloud Run application's actual database role has not yet been verified. Confirm the deployed secret's connection role before enabling RLS. Do not assume the administrative connection is the application's connection.

The current application bootstrap uses SQLAlchemy `create_all()`. Introduce versioned migrations before evolving the schema for production.

## Next engineering milestones

1. Complete the repository cleanup and review CI.
2. Verify the Cloud Run database connection role without exposing secret values; then apply the approved RLS remediation safely.
3. Design and migrate native PostgreSQL lead, opportunity, follow-up, agency-service, knowledge and audit tables as justified by the MVP.
4. Implement idempotent lead persistence and staff approval gates.
5. Keep customer replies as drafts until an authorized staff member approves them.
6. Test Telegram retries, duplicate updates, database persistence, authorization and audit history with synthetic data.
7. Deploy to staging only after review; production activation requires separate approval.

## Safety rules

- Never commit credentials, database URLs, Telegram tokens or private customer data.
- Do not enable the Telegram agent or change Cloud Run settings without an explicit rollout decision.
- Do not send customer messages, create CRM records or schedule follow-ups without the required staff approval.
- Preserve existing Supabase rows and the currently working webhook-only staging baseline.

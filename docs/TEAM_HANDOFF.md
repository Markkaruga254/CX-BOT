# CX-BOT Team Handoff

> [!IMPORTANT]
> ## Current status update — 4 December 2026
>
> This update supersedes the 3 December historical snapshot below wherever project IDs, deployment status, service URLs, runtime identities, or active resources differ.
>
> **Current status:** webhook-only staging is deployed and verified. The active GCP project is `gdp-event-avzbbp`, not the old `gdp-event-2igbn5` project. Cloud Run service `cxbot-staging` is running in `africa-south1` at https://cxbot-staging-975271317752.africa-south1.run.app. Active revision: `cxbot-staging-00002-zr4`.
>
> - Runtime service account: `cxbot-runtime@gdp-event-avzbbp.iam.gserviceaccount.com`.
> - Database: existing Supabase project `cofevutpmogiccaoqovk`, region `eu-west-1`.
> - Telegram bot: `@CXBotStaging2026_bot`; its webhook is registered to the current Cloud Run endpoint.
> - Secrets in the new project's Secret Manager: `cxbot-database-url`, `cxbot-telegram-bot-token`, and `cxbot-telegram-webhook-secret`. Never record or share their values.
> - `TELEGRAM_AGENT_ENABLED=false` remains mandatory in the currently deployed service. Cloud Tasks, Gemini processing, ERPNext writes and automated replies are not active in Cloud Run.
> - The deployed revision remains `cxbot-staging-00002-zr4` from source revision `83d7459`; webhook persistence and Telegram receipt behavior were verified on 4 December.
> - The unified Cloud Tasks worker and ERPNext-backed CRM adapter are now integrated into `main` (merge commit `1c6f4a8`). CI passed, but this newer source has **not yet been deployed** to Cloud Run.
> - The next staging deployment must keep `TELEGRAM_AGENT_ENABLED=false` until the Cloud Tasks queue, OIDC invoker, runtime IAM, Vertex AI access, and ERPNext Secret Manager bindings are verified.
> - ERPNext synthetic API validation passed for Lead creation, conversation-ID uniqueness, ToDo creation, and Opportunity creation. The synthetic records are documented in [docs/erpnext-lead-identity.md](erpnext-lead-identity.md).
> - The five existing Supabase tables have RLS disabled. Review the backend DB role and access policies before changing RLS; do not enable it blindly.
>
> See [docs/STAGING_DEPLOYMENT.md](STAGING_DEPLOYMENT.md) for the exact deployment configuration, current code-versus-deployed status, and safe next steps. **Do not run old-project commands or reuse old service-account names from the historical snapshot below.**
>
> **PR status:** PRs #8, #9, #10 and #15 have been merged. PR #2 is an older qualification-agent implementation superseded by the qualification architecture already on `main`; PR #13 is an older ERPNext adapter draft superseded by the idempotent adapter in PR #10. Other historical stacked PRs may remain open for reference; do not merge them over the integrated implementation.

---

## Historical snapshot — 3 December 2026 (superseded)


**Historical snapshot date:** 3 December 2026  
**Project:** CX-BOT — Telegram customer-experience and revenue-operations agent  
**Repository:** https://github.com/Markkaruga254/CX-BOT  
**Cloud project at snapshot time:** `gdp-event-2igbn5`  
**Historical status at snapshot time:** Paused pending GCP credits / billing restoration

> [!IMPORTANT]
> **Do not resume cloud integration work yet.** The GCP project currently reports `BILLING_DISABLED`. Secret Manager reads fail with `PERMISSION_DENIED` for that reason. This is a billing-state blocker, not evidence that the ERPNext credentials are wrong or that the ERPNext account lost access. The team agreed to pause until credits are available. Do not enable billing, change credentials, deploy, or enable the agent as part of this handoff.

This document is the working context for teammates taking over in the next few hours. It records what exists, what is known versus unverified, where the code is staged, and the safe order for resuming.

## 1. What we are building

CX-BOT is an AI-assisted customer experience and revenue operations agent for marketing agencies. It connects customer and staff conversations on Telegram to the agency's ERPNext CRM.

The business problem: campaigns generate attention and enquiries, but agencies can lose revenue when leads are not captured, qualified, assigned, followed up, or attributed to the campaign that generated them.

The intended workflow:

1. A prospect contacts an agency's Telegram bot, potentially through a campaign-specific deep link.
2. The webhook authenticates the Telegram update and durably records it.
3. Background processing loads conversation context and relevant CRM context.
4. Gemini interprets the message and proposes a structured response or a controlled tool action.
5. The backend validates permissions, tenant boundaries, required fields, and action policy.
6. Approved actions are performed through ERPNext's REST API.
7. The response and processing outcome are recorded and the customer is answered or escalated.
8. Follow-up tasks and campaign attribution help the team move enquiries through to revenue.

**ERPNext is the CRM system of record.** Our PostgreSQL database stores application state such as Telegram updates, conversation history, processing/idempotency state, and mappings. It must not become a second, conflicting CRM.

### MVP boundaries

- Telegram is the first customer/staff channel.
- One agency / one ERPNext connection is the initial deployment target; tenant boundaries should still be designed server-side for later multi-agency support.
- Vertex AI Gemini is the initial model provider.
- The model must never receive unrestricted ERPNext credentials, arbitrary SQL access, or arbitrary API execution.
- The backend—not the model—enforces authorization and validates every tool call.
- Sensitive/destructive actions require approval or remain unavailable.
- Customer messages are untrusted input; defend against prompt injection and attempts to override system policy.
- Follow-ups must re-check consent, opt-out, replies, conversion, and ownership before sending.

## 2. Current architecture and deployed resources

| Layer | Current choice / resource | Notes |
|---|---|---|
| API | FastAPI on Google Cloud Run | Service: `cxbot-staging` |
| Cloud Run region | `africa-south1` | Service URL below |
| Database | Supabase PostgreSQL 17.12 | Project ref `cofevutpmogiccaoqovk`, region `eu-west-1` |
| Queue | Google Cloud Tasks | Queue `telegram-inbox`, region `asia-south1` |
| AI | Vertex AI Gemini | Location `global`; configured model `gemini-3.8-flash` |
| Secrets | Google Secret Manager | Includes DB, Telegram, agent and ERPNext secrets |
| Logs | Cloud Logging / Monitoring | Cloud Run service logs |
| Code | GitHub | `Markkaruga254/CX-BOT` |

### Important endpoints and identifiers

- Cloud Run service: https://cxbot-staging-543087473127.africa-south1.run.app
- Telegram bot: https://t.me/CXBotStaging2026_bot
- Task target: `/internal/tasks/telegram` on the Cloud Run service.
- Cloud Tasks queue: `telegram-inbox` (`asia-south1`).
- GCP project ID: `gdp-event-2igbn5`.
- Supabase API URL: `https://cofevutpmogiccaoqovk.supabase.co`.

Do not paste tokens, API keys, database URLs, webhook secrets, or service credentials into chat, issues, commits, screenshots, or this document. Their Secret Manager secret names are listed below; retrieve them only through authorized workflows after billing is restored.

### Cloud Run configuration already established

- Service account: `cxbot-runtime@gdp-event-2igbn5.iam.gserviceaccount.com`.
- Cloud Tasks invoker service account: `cxbot-task-invoker@gdp-event-2igbn5.iam.gserviceaccount.com`.
- `APP_ENV=staging`.
- `TELEGRAM_AGENT_ENABLED=false` — **must remain false** until the integration is verified end to end.
- `GOOGLE_CLOUD_PROJECT=gdp-event-2igbn5`.
- `GOOGLE_CLOUD_LOCATION=global`.
- `VERTEX_AI_MODEL=gemini-3.8-flash`.
- Initial Cloud Run sizing was 1 vCPU / 1 GiB, min instances 0, max 3, concurrency 10–20, timeout 600 seconds.
- The Cloud Tasks queue was configured with max attempts 8, 10-second minimum backoff, 300-second maximum backoff, max concurrency 10, and dispatch rate 5/sec.
- The worker validates the Cloud Tasks OIDC token, audience, and expected invoker service-account identity in application code.
- Cloud Run is publicly reachable for Telegram's webhook. The internal task route validates OIDC itself. Consider separating public webhook and private worker services before production.

### Database state

The Supabase project is already created and connected to the staging app. The team confirmed these five tables exist:

- `conversations`
- `messages`
- `telegram_update_payloads`
- `telegram_update_processing`
- `telegram_update_receipts`

The current schema bootstrap uses SQLAlchemy `create_all`. This is acceptable only for the hackathon MVP; introduce Alembic migrations before production schema evolution. Supabase project creation had a $0 setup quote, but that does **not** mean ongoing usage is free.

## 3. Telegram integration status

- Staging bot created: `@CXBotStaging2026_bot`.
- Bot token and webhook secret are stored in Secret Manager; do not request them in chat.
- Webhook validates Telegram's secret-token header.
- Updates are persisted before the webhook returns HTTP 202.
- Duplicate Telegram update IDs are handled idempotently.
- Private-chat messages are associated with persistent conversations and stored in message history.
- Group-chat updates are acknowledged but not retained.
- Cloud Tasks moves processing out of the webhook request.
- The worker performs an atomic processing claim and validates OIDC.
- Agent auto-replies remain disabled by the feature flag. At the pause point, webhook ingestion/storage is the safe active behavior; do not assume customer-facing automated replies are enabled.

Known reliability concern: a Telegram send and its database persistence are not one atomic transaction. If Telegram accepts a message but the subsequent DB commit fails, a task retry may send a duplicate reply. A transactional outbox plus delivery reconciliation is a follow-up requirement before enabling autonomous replies for real customers.

## 4. ERPNext integration status

### Instance and integration identity

- ERPNext Desk: https://erpnext-iwv-dmq.c.frappe.cloud/desk
- API base: `https://erpnext-iwv-dmq.c.frappe.cloud`
- Existing integration identity: `karugamark874@gmail.com` (PBM account).
- Do not create another account or grant System Manager merely to work around permission-inspection limitations.
- API key and secret are stored in Secret Manager as `cxbot-erpnext-api-key` and `cxbot-erpnext-api-secret`.

When billing was working, API authentication was verified: `frappe.auth.get_logged_user` returned `karugamark874@gmail.com` with HTTP 200. API list reads for Lead, Opportunity, Contact, and ToDo each succeeded. The account is enabled, is a System User, and the PBM API Integration role checkbox was visible in Desk. The role's permission matrix showed Read/Write/Create for Lead, Opportunity, Contact, and ToDo, with Delete disabled.

Do not confuse a failed metadata/credential request caused by GCP `BILLING_DISABLED` with an ERPNext permission denial. Effective reads for the four doctypes above were already demonstrated. Communication create permission was not established; do not assume it is available.

### ERPNext schema findings already verified

**Lead**
- Writable: `first_name`, `last_name`, `email_id`, `mobile_no`, `company_name`, `company`.
- `lead_name` and `title` are read-only/computed.
- `status` is required and writable.
- The adapter must not try to write `lead_name`.

**Opportunity**
- Required fields include `naming_series`, `opportunity_from`, `party_name`, `status`, `company`, `transaction_date`, plus custom required fields `competitor` and `rate`.
- `amount`, `base_rate`, and `base_amount` are read-only/computed.
- The adapter must not invent a competitor or monetary rate. Obtain valid business values from the user/configuration or reject/defer creation until supplied.
- The current adapter branch uses a default company value of `Play Book Media`; confirm this is still correct for the target ERPNext company before real writes.
- The Opportunity Type lookup and Competitor list were not successfully verified after billing was disabled. Do not treat the failed request as proof that those records or permissions are absent.

**ToDo**
- `description` is required.
- `date`, `allocated_to`, `reference_type`, `reference_name`, and `status` are available fields.
- ToDo is the planned follow-up mechanism.

**Communication**
- The DocType has required fields and permission visibility did not establish create permission for the integration role. Treat communication logging as unverified until explicitly checked.

## 5. Secret Manager inventory

Known secret names (names only; never record values):

- `cxbot-database-url`
- `cxbot-telegram-bot-token`
- `cxbot-telegram-webhook-secret`
- `cxbot-agent-api-key`
- `cxbot-erpnext-api-key`
- `cxbot-erpnext-api-secret`

The Cloud Run runtime service account was granted access to the required secrets. A temporary agent API key was created and stored as `cxbot-agent-api-key`; review/rotate it later when the final auth design is settled.

**Billing blocker evidence:** a `gcloud secrets versions access latest` request returned `PERMISSION_DENIED` with reason `BILLING_DISABLED`. Subsequent ERPNext checks that depended on retrieving these secrets were therefore invalid. No credential rotation is warranted based on that failure alone.

## 6. Git branches and pull requests

The team uses feature branches and draft PRs. Keep `main` stable. Do not merge, close, retarget, or rewrite another teammate's branch without agreement.

| PR | Branch / purpose | State at pause |
|---|---|---|
| #6 | `feat/erpnext-crm-integration` — ERPNext integration foundation | Open draft; not merged |
| #7 | `feat/erpnext-crm-workflows` — CRM adapter workflows (based on #6) | Open draft; CI had passed; not merged |
| #8 | `feat/telegram-agent-orchestration` — Gemini orchestration milestone | Open draft; CI had passed; not merged |
| #9 | `feat/cloud-tasks-telegram-worker` — async worker, OIDC and idempotent processing | Open draft; CI had passed (36 tests); not merged |
| #10 | `fix/erpnext-live-schema-mapping` — live ERPNext field mapping/validation (based on #7) | Open draft; not merged; CI result was not confirmed at pause |

Useful links:
- PR #7: https://github.com/Markkaruga254/CX-BOT/pull/7
- PR #10: https://github.com/Markkaruga254/CX-BOT/pull/10
- CI run referenced for PR #9: https://github.com/Markkaruga254/CX-BOT/actions/runs/47213338926

PR #10 contains changes to map Lead creation to writable `first_name` / `last_name` rather than read-only `lead_name`, and to validate and map the required Opportunity fields including `competitor` and `rate`. Its tests were updated accordingly. A GitGuardian check was still in progress at the last check; do not claim PR #10 is green until GitHub confirms all checks.

A separate branch named `feat/erpnext-staging-wiring` was attempted from PR #9, but initial file writes failed with a 422 error because a required SHA was missing. No changes were committed and no PR was created from that attempt.

This handoff is being added on its own documentation branch. It must not alter the code branches or change the state of PRs #6–#10.

## 7. Known gaps and risks

Prioritize these before turning on the agent:

1. **Outbound delivery reliability:** add a transactional outbox / send reconciliation so a retry cannot silently duplicate customer replies.
2. **Live ERPNext validation:** after billing returns, verify secrets can be read, confirm the intended company, and verify required Competitor records/values and any Opportunity configuration. Do not fabricate required fields.
3. **Cloud Run ERPNext environment:** the instruction to attach `ERPNEXT_BASE_URL`, `ERPNEXT_API_KEY`, and `ERPNEXT_API_SECRET` to Cloud Run was given, but the user had not confirmed executing it. Verify actual service configuration before assuming the variables exist.
4. **CRM identity mapping:** avoid relying on phone-only duplicate detection. Add a durable conversation-to-ERPNext lead/opportunity mapping and robust duplicate handling.
5. **ToDo date/time semantics:** confirm timezone handling for follow-up due dates.
6. **Communication permissions:** confirm create permissions before implementing Communication writes.
7. **Migrations:** replace production reliance on `create_all` with Alembic migrations.
8. **Security hardening:** separate public webhook from private worker before production; review tenant isolation, staff authentication/authorization, audit trails, rate limits, prompt injection defenses, and secret rotation.
9. **Follow-up policy:** stop scheduled follow-ups when a prospect replies, opts out, converts, or becomes owned by a salesperson; re-check eligibility immediately before sending.
10. **Campaign attribution:** use Telegram deep links carrying campaign identifiers and persist campaign → enquiry → qualification → lead → opportunity → sale attribution.

## 8. Safe resume checklist (when credits are available)

Do these in order. Do not skip ahead to live customer automation.

### Gate 0 — Confirm permission to resume

- Confirm the team has GCP credits and the project billing account is active.
- Confirm the correct project is selected: `gdp-event-2igbn5`.
- Do not share billing account details, secrets, or credentials in public channels.

### Gate 1 — Restore cloud access and inspect, not mutate

- Verify Secret Manager reads work for the required secret names without printing secret values.
- Check Cloud Run service status and configuration.
- Confirm the Supabase database is reachable and the five expected tables remain present.
- Confirm Cloud Tasks queue state and service-account permissions.
- Check Cloud Run logs for startup/database errors.
- Keep `TELEGRAM_AGENT_ENABLED=false`.

### Gate 2 — Verify ERPNext without writing

- Confirm the existing API identity still authenticates as `karugamark874@gmail.com`.
- Re-check read access for Lead, Opportunity, Contact, and ToDo.
- Verify the Company value intended for new Opportunities.
- Inspect valid Competitor records and confirm how the business wants `competitor` and `rate` populated.
- Confirm whether the ERPNext environment variables/secrets are actually attached to Cloud Run.
- Do not create test records in the live ERPNext site without explicit approval and a clearly identified test record.

### Gate 3 — Review code and CI

- Review the dependency chain #6 → #7 → #10 and the separate Telegram chain #8 → #9.
- Inspect PR #10 checks; the result was not confirmed at pause.
- Review all open PRs and their diffs before any merge.
- Keep PRs open/draft until reviewers agree. No merge is implied by this handoff.

### Gate 4 — Controlled integration test

- Use a clearly marked test Telegram conversation and approved test CRM data.
- Start with read-only CRM operations.
- Test qualification and validation before enabling writes.
- Test Lead creation only after required data and duplicate handling are confirmed.
- Test Opportunity creation only when valid Company, Competitor, and rate values are supplied.
- Test ToDo follow-up creation and timezone behavior.
- Verify idempotency, retry behavior, audit records, and outbound delivery reconciliation.
- Keep customer-facing autonomous replies disabled until the full path is proven.

### Gate 5 — Enable only with explicit team approval

Only after all previous gates pass, decide whether to enable the agent flag. Record who approved it, what test evidence supports it, and the rollback procedure. Billing restoration alone is not a reason to enable autonomous actions.

## 9. Suggested work split for the next team session

While waiting for credits, teammates can work locally or review code without changing deployed resources:

- **Backend / reliability:** design the transactional outbox and retry-safe Telegram delivery; write tests.
- **ERPNext / CRM:** review PRs #6, #7 and #10; document exact required fields and validation; do not run live writes.
- **Security:** review OIDC validation, tenant boundaries, staff authorization, prompt injection defenses, and secret-handling.
- **Product / operations:** define lead qualification criteria, follow-up cadence, opt-out wording, escalation rules, and campaign attribution requirements.
- **QA:** prepare a repeatable staging test plan with test fixtures and expected outcomes.

All code changes should use separate feature branches and PRs. Do not push directly to `main`, do not rewrite existing feature branches, and do not merge another person's PR without explicit agreement.

## 10. Quick orientation for a new teammate

1. Read this document first.
2. Read the root `README.md` for the repository overview and local setup.
3. Review PR #9 to understand how Telegram updates are persisted and handed to Cloud Tasks.
4. Review PR #8 for the earlier orchestration flow, noting that its original process-local MockCRM is not the production CRM.
5. Review PR #7 and then PR #10 for ERPNext adapter behavior and schema corrections.
6. Ask the team before changing cloud resources or merging any PR.

### Local development (no cloud deployment required)

The README has the current local setup commands. Use a local `.env` populated with authorized development values; never commit it. Run:

```bash
ruff check .
pytest -q
```

Do not assume local tests require or should use the production ERPNext site. Prefer mocks/fixtures for development and integration tests against an explicitly designated test environment.

---

**Handoff principle:** preserve the working staging setup, keep the agent disabled, make progress safely in code/review while credits are unavailable, and resume cloud/ERPNext integration only after the team confirms billing is restored.

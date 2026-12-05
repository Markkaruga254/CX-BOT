# Native PostgreSQL lead workflow

## Scope

CX-BOT uses the existing Supabase PostgreSQL project as its application database and native lead-management system of record. This migration is additive: it preserves the existing Telegram conversation schema and every existing row.

The first migration adopts the existing conversation tables into Alembic with `checkfirst=True`. If those tables already exist, it does not alter them. On a fresh local PostgreSQL database, it creates the same base tables so the following migration can run.

The next migration adds:

- `staff_members`: Telegram identity, active flag and backend role.
- `campaigns`: campaign/source/medium attribution metadata.
- `agency_services`: verified PBM service catalogue and public price fields.
- `agency_knowledge`: agency facts with explicit draft/verified/archived state.
- `leads`: one native lead per source conversation, with qualification and pipeline state.
- `opportunities`: sales opportunities linked to leads, with amount, currency and stage.
- `follow_ups`: staff-owned follow-up tasks linked to leads/opportunities.
- `reply_drafts`: generated customer-facing text retained alongside autonomous outbox delivery state.
- `approval_requests`: immutable action payload snapshot, SHA-256 hash, reviewer and execution state.
- `outbound_messages`: transactional outbox for staff-approved Telegram replies, with sent/failed/unknown states.
- `audit_events`: record of system/staff actions and approval outcomes.

## Migration procedure

Hosted schema changes are explicit release operations. The FastAPI startup path no longer runs `Base.metadata.create_all()` against PostgreSQL.

Set `DATABASE_URL` to the existing Supabase Session Pooler connection string in the trusted environment, then run:

```bash
alembic upgrade head
alembic current
```

Never print the connection string or place it in shell history, CI logs, GitHub or chat. The application uses the SQLAlchemy async PostgreSQL driver already present in the repository.

The application connection pool is intentionally small for Cloud Run horizontal scaling. The Session Pooler uses port 5432; transaction mode is not selected because the current application expects session-mode semantics.

## Approval contract

The model may suggest facts and draft content, but it cannot write directly to the lead-management tables.

1. A customer turn is persisted with its conversation and qualification state.
2. The customer-facing reply is stored with a durable outbox record and delivered autonomously; delivery status is recorded separately from CRM approval.
3. A qualified buying enquiry creates a `lead.create` approval proposal containing a canonical payload snapshot. If a lead already exists for the conversation, changed qualification facts create a `lead.update` proposal instead.
4. Every approval proposal has a stable idempotency key and SHA-256 hash of the exact payload.
5. An active, provisioned staff member must approve or reject the proposal. The backend checks role permissions; a Telegram display name or model output is never an authorization signal.
6. Lead/opportunity/follow-up approvals execute their native database write in the same transaction as the approval and audit event.
7. Customer reply delivery remains autonomous: the draft and outbox row are committed together, then the worker dispatches the reply and records the Telegram message ID.
8. Ambiguous network outcomes become `unknown` and are never retried automatically. CRM writes remain separate and require staff approval.

Current roles:

| Role | Allowed approvals |
|---|---|
| admin | Lead, opportunity, follow-up and reply actions |
| sales | Lead, opportunity, follow-up and reply actions |
| marketing | Customer reply drafts only |

Staff are provisioned by trusted administrators in `staff_members`; this phase intentionally does not expose a public staff-provisioning endpoint.

## Stale and duplicate work

- A new customer message marks earlier pending reply drafts and their approval requests as `stale`.
- If qualification changes, a pending lead proposal with a different payload hash is marked `stale`.
- A duplicate Telegram update cannot create a second draft because `source_update_id` is unique and the update processor is idempotent.
- A lead is unique per conversation. Concurrent or repeated approvals cannot create duplicate lead records.
- Approval is bound to the exact stored payload. If the payload hash no longer matches, the request is marked stale and cannot execute.

## Security boundary

The eleven new business tables are backend-only. The migration revokes `anon` and `authenticated` privileges when those Supabase roles exist. They are not intended to be exposed through the Supabase Data API.

RLS is still disabled on the five pre-existing public conversation tables. Do not apply a blanket RLS change until the actual Cloud Run database role is verified and policies are designed for that role. The administrative connection's `BYPASSRLS` attribute is not evidence of the runtime role. This feature does not change the existing tables' RLS state.

## Not included in this phase

- Staff provisioning UI; initial staff members are provisioned through a trusted administrator process.
- Campaign attribution capture and reporting.
- Web-based CRM and agency knowledge management UI; the current operational controls are Telegram staff commands.
- CRM search, pipeline dashboards and campaign-to-revenue reporting.
- Automated follow-up delivery and reminder scheduling; staff can propose and approve follow-up records, but no reminder is sent automatically.
- Automated reconciliation tooling for outbox rows marked `unknown`; those require manual confirmation before retry.
- Cloud Run deployment, Secret Manager changes, Telegram agent activation or production rollout.

These remain separate, reviewable milestones.

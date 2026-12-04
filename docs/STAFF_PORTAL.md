# CX-BOT Telegram staff portal

## Authentication

The staff portal uses an individually provisioned work email and Supabase Auth email OTP. A Telegram account is paired only after Supabase verifies the OTP. Telegram usernames are not used as identity.

1. An administrator provisions a Supabase Auth user for the staff member's work email (invite/create it through the trusted Supabase admin workflow).
2. An administrator provisions a matching staff row with a unique `email`, `display_name`, `role`, and `is_active=true`.
3. Configure the backend environment with `SUPABASE_URL` and `SUPABASE_ANON_KEY`. The anon key is used server-side only; never place a service-role key in Telegram or a client.
4. Configure the Supabase Auth email template to send the six-digit `{{ .Token }}` value. The backend requests OTP with account creation disabled.
5. In a private chat with the bot, send `/staff login work@example.com`.
6. Enter the emailed code using `/staff verify 123456`.
7. Use `/staff logout` to revoke the current staff sessions.

The email must already exist as both a Supabase Auth identity and an active `staff_members` row. OTP sign-in is requested with account creation disabled. The bot does not create staff accounts or grant roles. A successful login creates a server-side session with a 12-hour maximum lifetime. Each staff operation still checks the active staff record and current role. Suspending a staff row immediately blocks access because active-staff lookup requires `is_active=true`.

Portal entry phrases such as `/admin`, `admin portal`, or `staff portal` only display the sign-in instructions; they do not grant access.

## Roles

Supported roles are:

- `admin`
- `sales_manager`, `sales`
- `marketing_manager`, `marketing`
- `support_manager`, `support`

Managers see records assigned to members of their own `staff_team_memberships`. Sales users can access their own assigned CRM records and the unassigned qualified buying-lead queue. The admin role is organization-wide.

Team membership is provisioned in `staff_team_memberships`; a manager with no team memberships can see only their own assignments. The backend remains the authorization boundary.

## Telegram commands

After sign-in, the bot presents an inline keyboard for Dashboard, Customer Inbox, Leads, Pipeline, Follow-ups, Approvals, and Help. The same actions remain available as text commands.

- `/dashboard` — assigned workload summary.
- `/customers` — assigned customer conversations.
- `/conversation <id>` — inspect recent messages for an assigned conversation.
- `/assign-conversation <conversation-id> <staff-id>` — admin/team-manager assignment; creates an immutable assignment-history event and audit event.
- `/leads [status]`, `/lead <id>`, `/pipeline`, `/followups` — sales CRM views.
- `/assign-lead <lead-id> <staff-id>` — admin/sales-manager assignment with audit history.
- `/inbox`, `/approve <id>`, `/reject <id> <reason>` — the existing approval inbox and workflow.
- `/knowledge`, `/propose-knowledge`, `/verify-knowledge`, `/archive-knowledge` — existing verified-knowledge workflow.

The existing `/inbox` remains the approval inbox. Customer conversations are surfaced separately through `/customers`.

## Qualified lead handoff

When the customer qualification state reaches `qualified` with `intent=buying`, the backend creates one lead linked to the conversation in the same database transaction that queues the autonomous reply. The unique conversation constraint makes this idempotent. The handoff is therefore persisted before the customer-facing reply can be delivered. The creation is recorded in `audit_events`.

## Database rollout

This implementation adds Alembic revision `20261204_03` after `20261204_02`. It adds nullable email/Auth identity fields, team membership, revocable sessions, short-lived login challenges, conversation assignment, and assignment history. It expands the staff-role check constraint without changing existing role values.

Apply the migration to staging only after reviewing the branch and taking the normal database backup/snapshot:

```bash
alembic upgrade head
```

The hosted application checks for the new tables at startup and will fail closed with a schema-not-ready error if the migration has not been applied. Do not deploy the feature branch to production as part of this rollout.

## Compatibility and safety

- Customer qualification and autonomous reply delivery remain in the existing processor.
- Staff portal commands and portal-entry phrases are routed away from customer qualification.
- Existing Telegram-only staff records without email continue to work during migration; email-linked accounts require a live session.
- No browser-side Supabase client, service-role key, or direct database access is introduced.
- Sensitive staff role administration and destructive-operation confirmation are not exposed as Telegram commands in this initial rollout.
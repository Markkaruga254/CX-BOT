# Conversational agent behavior

CX-BOT is an AI-powered customer-experience and lead-intake agent for marketing agencies. It is not intended to be a static FAQ bot or a three-question form.

## Per-message flow

1. Receive and persist the Telegram update.
2. Load the current qualification state and recent conversation messages.
3. Load active agency services and verified agency knowledge from PostgreSQL. Draft and archived knowledge are excluded.
4. Pass the verified agency context, recent conversation, known lead facts and latest customer message to Gemini.
5. Gemini returns a contextual customer-facing response and structured fact extraction.
6. The backend merges facts without erasing previously known values and derives qualification status.
7. The backend persists the conversation and queues the reply for immediate autonomous delivery.
8. The outbound worker sends the reply through Telegram and records sent, failed or unknown delivery state. No staff approval is required.
9. A qualified buying enquiry creates a `lead.create` approval proposal from the persisted qualification facts. The customer message never writes a lead row directly; an active sales/admin staff member must approve the proposal before the native lead is created. Customer messages do not autonomously create opportunities or follow-up tasks.

The /start and /help commands return a deterministic welcome message and do not invoke Gemini.

## Agency profile

Set the AGENCY_PROFILE environment variable to the approved agency knowledge. It should include verified service descriptions, target customers, operating locations, discovery process, public pricing (if approved), working hours and escalation expectations.

Do not add credentials, private customer records or unsupported claims. If a service, price or policy is not present in the profile, the model is instructed to say it cannot confirm the detail and offer to connect the customer with the team.

The default profile is intentionally conservative. It does not invent a service catalogue.

## Qualification policy

An enquiry is qualified only when all conditions hold:
- service_interest is known;
- contact_name or contact_phone is known;
- timeline is known;
- intent is buying.

Research, support and general information requests should be answered without forcing qualification. Qualification state is stored with the conversation and remains subject to staff review.

## Current limitations

Native lead, opportunity, follow-up, campaign, agency-service and knowledge tables are introduced through reviewed Alembic migrations. Only active services and verified knowledge records are supplied to Gemini; draft or archived records are excluded. Provisioned staff can use Telegram inbox commands to review and approve CRM proposals. Customer replies remain autonomous and are delivered through the transactional outbox; delivery states are recorded, and ambiguous delivery is not retried automatically. Staff can inspect leads and pipeline state and propose follow-ups; the follow-up is created only after approval. Staff can propose follow-ups, but creation remains approval-gated. Sales/admin staff can inspect leads and pipeline state. Sales can propose agency knowledge; only an admin can verify or archive it. Only active services and verified knowledge records are supplied to Gemini. Campaign attribution, automated follow-up reminders and a web CRM dashboard remain future work.

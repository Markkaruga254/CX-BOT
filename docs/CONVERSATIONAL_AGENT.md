# Conversational agent behavior

CX-BOT is an AI-powered customer-experience and lead-intake agent for marketing agencies. It is not intended to be a static FAQ bot or a three-question form.

## Per-message flow

1. Receive and persist the Telegram update.
2. Load the current qualification state and the most recent conversation messages.
3. Pass the agency profile, recent conversation, known lead facts and latest customer message to Gemini.
4. The backend loads active agency services and verified agency knowledge from PostgreSQL and combines them with the configured agency profile. Gemini returns a customer-facing response and structured fact extraction in one response.
5. The backend merges facts without erasing previously known values and derives qualification status.
6. The backend persists qualification state with the conversation and creates a reply draft for staff review.
7. When qualification is complete, the backend creates a lead-creation approval proposal. It does not create the lead until authorized staff approve the exact proposal.
8. The processor never sends customer-facing replies automatically. Approval marks a draft ready for a separate dispatch/outbox workflow.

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

Native lead, opportunity, follow-up, campaign, agency-service and knowledge tables are introduced through reviewed Alembic migrations. Only active services and verified knowledge records are supplied to Gemini; draft or archived records are excluded. Provisioned staff can use Telegram inbox commands to review and approve CRM proposals and customer reply drafts. Approved replies are dispatched through a transactional outbox; ambiguous delivery is not retried automatically. Staff can inspect leads and pipeline state and propose follow-ups; the follow-up is created only after approval. Campaign attribution, automated follow-up reminders and a web CRM dashboard remain future work.

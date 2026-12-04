# Conversational agent behavior

CX-BOT is an AI-powered customer-experience and revenue-operations agent for marketing agencies. It is not intended to be a static FAQ bot or a three-question form.

## Per-message flow

1. Receive and persist the Telegram update.
2. Load the current qualification state and the most recent conversation messages.
3. Pass the agency profile, recent conversation, known lead facts and latest customer message to Gemini.
4. Gemini returns a customer-facing response and structured fact extraction in one response.
5. The backend merges facts without erasing previously known values and derives qualification status.
6. The backend creates an ERPNext Lead only for buying intent with a service interest, contact name or phone, and timeline.
7. Confirm CRM creation to the customer only after ERPNext confirms success.

The /start and /help commands return a deterministic welcome message and do not invoke Gemini.

## Agency profile

Set the AGENCY_PROFILE environment variable to the approved agency knowledge. It should include verified service descriptions, target customers, operating locations, discovery process, public pricing (if approved), working hours and escalation expectations.

Do not add credentials, private customer records or unsupported claims. If a service, price or policy is not present in the profile, the model is instructed to say it cannot confirm the detail and offer to connect the customer with the team.

The default profile is intentionally conservative. It does not invent a service catalogue.

## Qualification policy

A Lead is eligible only when all conditions hold:
- service_interest is known;
- contact_name or contact_phone is known;
- timeline is known;
- intent is buying.

Research, support and general information requests should be answered without forcing lead qualification.

## Current limitations

This milestone adds contextual conversation and extraction. It does not yet implement arbitrary CRM tool calling, CRM search, Opportunity progression, scheduled follow-up execution, campaign attribution, staff inbox or autonomous sales decisions. Those remain separate controlled workflows and must not be represented as already available to the customer.

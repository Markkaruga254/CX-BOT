# ERPNext Lead identity field

CX-BOT uses a stable conversation identifier as the idempotency key for ERPNext
Lead creation. Phone numbers and email addresses are contact attributes, not
identity keys: they may be absent, shared, or changed.

## Required Custom Field

On the ERPNext site, open **Customize Form**, select **Lead**, and add:

| Property | Value |
|---|---|
| Label | CX-BOT Conversation ID |
| Field Type | Data |
| Fieldname | `custom_cxbot_conversation_id` |
| Insert After | `status` |
| Unique | Enabled |
| Read Only | Enabled |
| Mandatory | Disabled |
| No Copy | Enabled |
| In List View | Disabled |

The field is present in the live ERPNext Lead DocType with the configuration
above. Its unique constraint is enforced by ERPNext itself; application-side
pre-checks alone do not protect against concurrent requests.

## Integration account permissions

The administrator confirmed that the enabled `pbm_integration_bot` account has
the `PBM API Integration` role and Role Profile. The live Lead DocType
permission metadata independently confirms that this role has Read, Create,
and Write at permission level 0, without Delete, Submit, Cancel, Amend,
Export, Import, or Share.

The integration authenticated successfully and performed the MVP API checks
below. These successful operations demonstrate the effective Lead read/create
permissions needed by the current workflow. Do not grant System Manager or
unrestricted administrator access as a workaround.

The `custom_cxbot_conversation_id` field remains at permission level 0 and
marked Read Only. A successful API create test confirmed that ERPNext accepts
the conversation ID during API insertion while preserving the Read Only field
configuration. The Read Only property therefore does not block the supported
server-side API create path used by CX-BOT.

## MVP API validation (4 December 2026)

The following tests were performed against the live MVP ERPNext instance using
synthetic, clearly labelled test data only:

| Test | Result |
|---|---|
| API authentication | Passed |
| Lead create with `custom_cxbot_conversation_id` | Passed |
| Read back created Lead and conversation ID | Passed |
| Duplicate insert with the same conversation ID | Rejected by ERPNext unique constraint |
| Confirm only one Lead exists for the test conversation ID | Passed |
| Create ToDo linked to the synthetic Lead | Passed |
| Read back linked ToDo | Passed |
| Create Opportunity linked to the synthetic Lead | Passed |
| Read back Opportunity and amount in KES | Passed |

Synthetic records retained for MVP demonstration:

- Lead: `CRM-LEAD-2026-00002`
- Conversation ID: `CXBOT-MVP-VERIFY-20261204-1139Z`
- ToDo: `3099sdoov7`
- Opportunity: `CRM-OPP-2026-00002` (KES 1,000 synthetic amount)

The records are explicitly labelled as CX-BOT synthetic tests and contain no
real customer information. The integration role intentionally has no Delete
permission, so these records were not removed through the integration account.

## Application behavior

- Every CX-BOT-created Lead stores its originating conversation ID in this field.
- Before creating a Lead, CX-BOT searches this field for an existing record.
- If two requests race, ERPNext's unique constraint rejects the duplicate insert;
  CX-BOT then reads the winning Lead by the same conversation ID.
- Multiple matches are treated as a data-integrity error and fail closed.
- Phone and email remain ordinary contact fields and are not used as the
  conversation idempotency key.
- Existing Leads created manually may leave this field empty.

## Opportunity mapping

The live Opportunity DocType uses these fields:

- Required: `naming_series`, `opportunity_from`, `party_name`, `status`,
  `company`, and `transaction_date`.
- Optional amount: `opportunity_amount`.
- Optional competitor links: `competitors` child table, with each row containing
  a `competitor` Link to the Competitor DocType.

Do not send top-level `competitor` or `rate` fields. The current integration
maps a supplied amount to `opportunity_amount` and a supplied competitor to
the `competitors` child table. Both are optional in the live ERPNext schema.
The integration role already has Opportunity Read/Create/Write permission.
Competitor lookup is not needed for the basic MVP Opportunity path when no
competitor is supplied.

## Remaining integration validation

The live API has now verified Lead creation, conversation ID population,
read-back, uniqueness enforcement, ToDo creation, and Opportunity creation.
The remaining work is to exercise the application-level Telegram-to-ERPNext
workflow in staging. Keep the Telegram agent disabled until the staging
workflow checks pass; do not activate production automation as part of this
MVP test.

For deployments managed as code, create the equivalent `Custom Field` record
for DocType `Lead` with `fieldtype=Data`, `fieldname=custom_cxbot_conversation_id`,
`unique=1`, `read_only=1`, `reqd=0`, and `no_copy=1`. Apply it through the
site's normal migration/deployment process.

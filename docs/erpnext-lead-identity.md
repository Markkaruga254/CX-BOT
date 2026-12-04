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

The field is now present in the live ERPNext Lead DocType with the configuration
above. Its unique constraint is enforced by ERPNext itself; application-side
pre-checks alone do not protect against concurrent requests.

The connected CX-BOT integration account has successfully queried the Lead
DocType while requesting this field. API write access has not yet been verified.
Because the field is marked read-only, do not assume that create-time API
population works until the administrator confirms it or a safe, non-customer
test method is agreed.

For deployments managed as code, create the equivalent `Custom Field` record
for DocType `Lead` with `fieldtype=Data`, `fieldname=custom_cxbot_conversation_id`,
`unique=1`, `read_only=1`, `reqd=0`, and `no_copy=1`. Apply it through the
site's normal migration/deployment process.

## Application behavior

- Every CX-BOT-created Lead stores its originating conversation ID in this field.
- Before creating a Lead, CX-BOT searches this field for an existing record.
- If two requests race, ERPNext's unique constraint rejects the duplicate insert;
  CX-BOT then reads the winning Lead by the same conversation ID.
- Multiple matches are treated as a data-integrity error and fail closed.
- Phone and email remain ordinary contact fields and are not used as the
  conversation idempotency key.
- Existing Leads created manually may leave this field empty.

## Deployment verification

Before enabling CRM writes, verify that the dedicated CX-BOT integration
account can populate this field during Lead creation as well as read it back.
Do not use a real customer Lead as a permission test. Keep the Telegram agent
disabled and live CRM writes gated until this verification is complete.

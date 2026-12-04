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
| Insert After | `mobile_no` |
| Unique | Enabled |
| Read Only | Enabled |
| Mandatory | Disabled |
| No Copy | Enabled |
| In List View | Disabled |

Save the form and reload the Lead DocType. The field must be available to the
integration API user when creating and reading Lead documents. The unique
constraint must be enforced by ERPNext itself; application-side pre-checks alone
do not protect against concurrent requests.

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

Before enabling CRM writes, an ERPNext administrator must verify that the field
exists, is marked unique, and is readable/writable by the dedicated CX-BOT
integration account. A read-only metadata check should confirm the field's
fieldname and unique setting. Do not enable the Telegram agent or perform live
Lead writes as part of this setup verification.

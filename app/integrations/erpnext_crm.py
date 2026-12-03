from datetime import date
from typing import Any

from app.agent.crm import CRMPort
from app.agent.schemas import QualificationState
from app.integrations.erpnext import ERPNextClient


class CRMValidationError(ValueError):
    """Raised when an agent workflow cannot safely map to an ERPNext record."""


class ERPNextCRM(CRMPort):
    """Maps approved CX-BOT workflows to a small set of ERPNext CRM fields.

    This layer deliberately does not accept arbitrary DocTypes or model-generated
    field dictionaries. ERPNext remains the system of record.
    """

    def __init__(self, client: ERPNextClient) -> None:
        self._client = client

    async def find_lead_by_phone(self, phone: str) -> dict[str, Any] | None:
        normalized_phone = phone.strip()
        if not normalized_phone:
            return None
        matches = await self._client.list_docs(
            "Lead",
            fields=["name", "lead_name", "mobile_no", "company_name"],
            filters=[["mobile_no", "=", normalized_phone]],
            limit_page_length=1,
        )
        return matches[0] if matches else None

    async def create_lead(
        self, *, conversation_id: str, qualification: QualificationState
    ) -> str:
        # The conversation ID is intentionally not written to a guessed custom field.
        # Durable idempotency is handled by the conversation/CRM mapping layer.
        del conversation_id
        if qualification.status != "qualified":
            raise CRMValidationError("Only qualified conversations may create CRM leads")

        phone = qualification.contact_phone.strip() if qualification.contact_phone else ""
        if phone:
            existing = await self.find_lead_by_phone(phone)
            if existing and existing.get("name"):
                return str(existing["name"])

        lead_name = (
            qualification.contact_name
            or qualification.business_name
            or phone
        )
        if not lead_name:
            raise CRMValidationError("A lead requires a contact name, business name or phone")

        values: dict[str, Any] = {
            "lead_name": lead_name,
            "status": "Lead",
        }
        if qualification.business_name:
            values["company_name"] = qualification.business_name
        if phone:
            values["mobile_no"] = phone

        created = await self._client.create_doc("Lead", values)
        name = created.get("name")
        if not name:
            raise CRMValidationError("ERPNext created a Lead without returning its name")
        return str(name)

    async def create_opportunity(self, *, lead_id: str, title: str) -> str:
        normalized_title = title.strip()
        if not lead_id.strip() or not normalized_title:
            raise CRMValidationError("An opportunity requires a lead ID and title")
        created = await self._client.create_doc(
            "Opportunity",
            {
                "opportunity_from": "Lead",
                "party_name": lead_id.strip(),
                "opportunity_type": "Sales",
                "title": normalized_title[:140],
                "status": "Open",
            },
        )
        name = created.get("name")
        if not name:
            raise CRMValidationError(
                "ERPNext created an Opportunity without returning its name"
            )
        return str(name)

    async def create_followup(
        self,
        *,
        lead_id: str,
        description: str,
        due_date: date,
        allocated_to: str | None = None,
    ) -> str:
        normalized_description = description.strip()
        if not lead_id.strip() or not normalized_description:
            raise CRMValidationError("A follow-up requires a lead ID and description")
        if due_date < date.today():
            raise CRMValidationError("A follow-up due date cannot be in the past")

        values: dict[str, Any] = {
            "description": normalized_description[:2000],
            "reference_type": "Lead",
            "reference_name": lead_id.strip(),
            "date": due_date.isoformat(),
            "status": "Open",
        }
        if allocated_to:
            normalized_assignee = allocated_to.strip()
            if not normalized_assignee or len(normalized_assignee) > 140:
                raise CRMValidationError("The follow-up assignee is invalid")
            values["allocated_to"] = normalized_assignee

        created = await self._client.create_doc("ToDo", values)
        name = created.get("name")
        if not name:
            raise CRMValidationError("ERPNext created a ToDo without returning its name")
        return str(name)

from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

from app.agent.crm import CRMPort
from app.agent.schemas import QualificationState
from app.integrations.erpnext import ERPNextClient


class CRMValidationError(ValueError):
    """Raised when an agent workflow cannot safely map to an ERPNext record."""


class ERPNextCRM(CRMPort):
    """Maps approved CX-BOT workflows to the verified ERPNext CRM schema."""

    OPPORTUNITY_NAMING_SERIES = "CRM-OPP-.YYYY.-"
    CONVERSATION_ID_FIELD = "custom_cxbot_conversation_id"

    def __init__(
        self,
        client: ERPNextClient,
        *,
        company: str = "Play Book Media",
    ) -> None:
        self._client = client
        self._company = company.strip()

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

    async def find_lead_by_conversation_id(
        self, conversation_id: str
    ) -> dict[str, Any] | None:
        normalized_id = conversation_id.strip()
        if not normalized_id:
            raise CRMValidationError("A conversation ID is required for CRM idempotency")
        matches = await self._client.list_docs(
            "Lead",
            fields=["name", self.CONVERSATION_ID_FIELD],
            filters=[[self.CONVERSATION_ID_FIELD, "=", normalized_id]],
            limit_page_length=2,
        )
        if len(matches) > 1:
            raise CRMValidationError(
                "ERPNext returned multiple Leads for a unique CX-BOT conversation ID"
            )
        return matches[0] if matches else None

    async def create_lead(
        self, *, conversation_id: str, qualification: QualificationState
    ) -> str:
        normalized_conversation_id = conversation_id.strip()
        if not normalized_conversation_id:
            raise CRMValidationError("A conversation ID is required for CRM idempotency")
        if qualification.status != "qualified":
            raise CRMValidationError("Only qualified conversations may create CRM leads")

        existing = await self.find_lead_by_conversation_id(normalized_conversation_id)
        if existing and existing.get("name"):
            return str(existing["name"])

        phone = qualification.contact_phone.strip() if qualification.contact_phone else ""
        contact = (qualification.contact_name or "").strip()
        business = (qualification.business_name or "").strip()
        if not contact and not business and not phone:
            raise CRMValidationError("A lead requires a contact name, business name or phone")

        # ERPNext's Lead.lead_name is read-only on this instance. first_name is writable.
        display_name = contact or business or phone
        name_parts = display_name.split(maxsplit=1)
        values: dict[str, Any] = {
            "first_name": name_parts[0],
            "status": "Lead",
            self.CONVERSATION_ID_FIELD: normalized_conversation_id,
        }
        if len(name_parts) == 2:
            values["last_name"] = name_parts[1]
        if business:
            values["company_name"] = business
        if phone:
            values["mobile_no"] = phone

        try:
            created = await self._client.create_doc("Lead", values)
        except Exception as create_error:
            # A unique-field conflict or an ambiguous network failure may mean another
            # request already created the Lead. Resolve by the unique conversation key.
            try:
                existing = await self.find_lead_by_conversation_id(
                    normalized_conversation_id
                )
            except Exception:
                raise create_error from None
            if existing and existing.get("name"):
                return str(existing["name"])
            raise create_error

        name = created.get("name")
        if not name:
            # Recover if ERPNext committed the insert but the response was incomplete.
            existing = await self.find_lead_by_conversation_id(normalized_conversation_id)
            if existing and existing.get("name"):
                return str(existing["name"])
            raise CRMValidationError("ERPNext created a Lead without returning its name")
        return str(name)

    async def create_opportunity(
        self,
        *,
        lead_id: str,
        title: str,
        competitor: str | None = None,
        amount: Decimal | str | int | None = None,
    ) -> str:
        normalized_lead_id = lead_id.strip()
        normalized_title = title.strip()
        normalized_competitor = (competitor or "").strip()
        if not normalized_lead_id or not normalized_title:
            raise CRMValidationError("An opportunity requires a lead ID and title")
        if not self._company:
            raise CRMValidationError("ERPNext company must be configured")

        normalized_amount: Decimal | None = None
        if amount is not None:
            try:
                normalized_amount = Decimal(str(amount))
            except (InvalidOperation, ValueError) as exc:
                raise CRMValidationError(
                    "Opportunity amount must be a valid currency amount"
                ) from exc
            if not normalized_amount.is_finite() or normalized_amount < 0:
                raise CRMValidationError(
                    "Opportunity amount must be a finite non-negative amount"
                )

        values: dict[str, Any] = {
            "naming_series": self.OPPORTUNITY_NAMING_SERIES,
            "opportunity_from": "Lead",
            "party_name": normalized_lead_id,
            "title": normalized_title[:140],
            "status": "Open",
            "company": self._company,
            "transaction_date": date.today().isoformat(),
        }
        if normalized_amount is not None:
            values["opportunity_amount"] = float(normalized_amount)
        if normalized_competitor:
            # ERPNext stores competitors in a child table, not a top-level field.
            values["competitors"] = [{"competitor": normalized_competitor}]

        created = await self._client.create_doc("Opportunity", values)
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
        normalized_lead_id = lead_id.strip()
        if not normalized_lead_id or not normalized_description:
            raise CRMValidationError("A follow-up requires a lead ID and description")
        if due_date < date.today():
            raise CRMValidationError("A follow-up due date cannot be in the past")

        values: dict[str, Any] = {
            "description": normalized_description[:2000],
            "reference_type": "Lead",
            "reference_name": normalized_lead_id,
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

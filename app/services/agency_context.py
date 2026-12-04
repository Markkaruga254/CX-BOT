from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db.models import AgencyKnowledge, AgencyService


class AgencyContextService:
    """Builds model context exclusively from active services and verified knowledge."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def build(self) -> str:
        settings = get_settings()
        services = (
            await self._session.scalars(
                select(AgencyService)
                .where(AgencyService.is_active.is_(True))
                .order_by(AgencyService.name.asc())
                .limit(50)
            )
        ).all()
        knowledge = (
            await self._session.scalars(
                select(AgencyKnowledge)
                .where(AgencyKnowledge.verification_status == "verified")
                .order_by(AgencyKnowledge.category.asc(), AgencyKnowledge.created_at.desc())
                .limit(100)
            )
        ).all()

        sections = [settings.agency_profile.strip()]
        if services:
            sections.append(
                "Active agency services (database source of truth):\n"
                + "\n".join(
                    self._service_line(item)
                    for item in services
                )
            )
        if knowledge:
            sections.append(
                "Verified agency knowledge (database source of truth):\n"
                + "\n".join(
                    f"- [{item.category}] {item.question}: {item.answer}"
                    for item in knowledge
                )
            )
        return "\n\n".join(section for section in sections if section)
    
    @staticmethod
    def _service_line(service: AgencyService) -> str:
        price = (
            f"{service.currency} {service.public_price:,.2f}"
            if service.public_price is not None
            else "Price not publicly confirmed"
        )
        return (
            f"- {service.name}: {service.description}. "
            f"Target customer: {service.target_customer or 'Not specified'}. "
            f"Public price: {price}."
        )

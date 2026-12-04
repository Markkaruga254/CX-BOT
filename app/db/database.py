from collections.abc import AsyncIterator

from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.db.models import Base


class Database:
    REQUIRED_TABLES = (
        "staff_members",
        "campaigns",
        "agency_services",
        "agency_knowledge",
        "leads",
        "opportunities",
        "follow_ups",
        "reply_drafts",
        "approval_requests",
        "outbound_messages",
        "audit_events",
        "staff_teams",
        "staff_team_memberships",
        "staff_sessions",
        "staff_login_challenges",
        "conversation_assignment_events",
    )

    def __init__(self, database_url: str) -> None:
        engine_options = {"pool_pre_ping": True}
        if not database_url.startswith("sqlite"):
            engine_options.update(pool_size=2, max_overflow=1)
        self.engine = create_async_engine(database_url, **engine_options)
        self.sessions = async_sessionmaker(
            self.engine, class_=AsyncSession, expire_on_commit=False
        )

    async def initialize(self) -> None:
        # SQLite is used only by local tests and development. Hosted PostgreSQL
        # schema changes are applied explicitly through reviewed Alembic migrations.
        if self.engine.dialect.name == "sqlite":
            async with self.engine.begin() as connection:
                await connection.run_sync(Base.metadata.create_all)
            return

        async with self.engine.connect() as connection:
            await connection.execute(text("SELECT 1"))
            for table in self.REQUIRED_TABLES:
                exists = await connection.scalar(
                    text("SELECT to_regclass(:table_name)"),
                    {"table_name": f"public.{table}"},
                )
                if exists is None:
                    raise RuntimeError(
                        "Database schema is not ready. Run 'alembic upgrade head' "
                        f"before starting CX-BOT; missing public.{table}."
                    )

    async def session(self) -> AsyncIterator[AsyncSession]:
        async with self.sessions() as session:
            yield session

    async def close(self) -> None:
        await self.engine.dispose()

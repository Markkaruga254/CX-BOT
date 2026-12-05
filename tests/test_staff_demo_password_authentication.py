from datetime import UTC, datetime
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.db.database import Database
from app.db.models import StaffLoginChallenge, StaffMember, StaffSession
from app.db.repository import ConversationRepository
from app.services.staff_authentication import StaffAuthenticationService, StaffLoginError


@pytest.mark.asyncio
async def test_demo_password_pairs_provisioned_staff_and_creates_session():
    database = Database("sqlite+aiosqlite:///:memory:")
    await database.initialize()
    password = "Demo-Only-Password-2026!"
    staff_id = str(uuid4())
    service = StaffAuthenticationService(
        database=database, auth=None, demo_password_auth=True
    )
    async with database.sessions() as session:
        session.add(
            StaffMember(
                id=staff_id,
                email="admin@example.com",
                auth_user_id="existing-auth-user-id",
                password_hash=service.hash_demo_password(password),
                display_name="Demo Admin",
                role="admin",
                is_active=True,
            )
        )
        await session.commit()
    try:
        response = await service.request_login(
            telegram_user_id=7001, email="ADMIN@example.com"
        )
        assert "/staff verify <password>" in response
        result = await service.verify_login(telegram_user_id=7001, code=password)
        assert "Signed in as Demo Admin" in result
        async with database.sessions() as session:
            staff = await ConversationRepository(session).get_active_staff(7001)
            assert staff is not None
            assert staff.auth_user_id == "existing-auth-user-id"
            assert await session.scalar(select(StaffSession.id)) is not None
            challenge = await session.scalar(select(StaffLoginChallenge))
            assert challenge.consumed_at is not None
        assert await service.logout(7001) == "You have been signed out of the staff portal."
        async with database.sessions() as session:
            assert await ConversationRepository(session).get_active_staff(7001) is None
    finally:
        await database.close()


@pytest.mark.asyncio
async def test_demo_password_rejects_wrong_password_and_locks_challenge_after_five_attempts():
    database = Database("sqlite+aiosqlite:///:memory:")
    await database.initialize()
    service = StaffAuthenticationService(
        database=database, auth=None, demo_password_auth=True
    )
    async with database.sessions() as session:
        session.add(
            StaffMember(
                id=str(uuid4()),
                email="admin@example.com",
                auth_user_id="existing-auth-user-id",
                password_hash=service.hash_demo_password("Correct-Password-2026!"),
                display_name="Demo Admin",
                role="admin",
                is_active=True,
            )
        )
        await session.commit()
    try:
        await service.request_login(telegram_user_id=7002, email="admin@example.com")
        for _ in range(5):
            with pytest.raises(StaffLoginError, match="incorrect"):
                await service.verify_login(telegram_user_id=7002, code="Wrong-Password-2026!")
        with pytest.raises(StaffLoginError, match="No valid sign-in request"):
            await service.verify_login(telegram_user_id=7002, code="Wrong-Password-2026!")
    finally:
        await database.close()


@pytest.mark.asyncio
async def test_demo_password_does_not_pair_an_unprovisioned_auth_identity():
    database = Database("sqlite+aiosqlite:///:memory:")
    await database.initialize()
    service = StaffAuthenticationService(
        database=database, auth=None, demo_password_auth=True
    )
    async with database.sessions() as session:
        session.add(
            StaffMember(
                id=str(uuid4()),
                email="admin@example.com",
                auth_user_id=None,
                password_hash=service.hash_demo_password("Correct-Password-2026!"),
                display_name="Unlinked Admin",
                role="admin",
                is_active=True,
            )
        )
        await session.commit()
    try:
        response = await service.request_login(
            telegram_user_id=7003, email="admin@example.com"
        )
        assert "If that email belongs" in response
        with pytest.raises(StaffLoginError, match="No valid sign-in request"):
            await service.verify_login(
                telegram_user_id=7003, code="Correct-Password-2026!"
            )
    finally:
        await database.close()

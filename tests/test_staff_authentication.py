import re
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import select

from app.db.database import Database
from app.db.models import StaffMember, StaffSession
from app.db.repository import ConversationRepository
from app.integrations.supabase_auth import SupabaseAuthClient
from app.services.staff_authentication import StaffAuthenticationService


@pytest.mark.asyncio
async def test_email_otp_pairs_staff_identity_to_telegram_and_creates_session():
    database = Database("sqlite+aiosqlite:///:memory:")
    await database.initialize()
    requests = []

    def auth_handler(request):
        requests.append(request)
        if request.url.path.endswith("/otp"):
            return httpx.Response(200, json={})
        if request.url.path.endswith("/verify"):
            return httpx.Response(
                200, json={"access_token": "short-lived-test-token", "token_type": "bearer"}
            )
        if request.url.path.endswith("/user"):
            return httpx.Response(
                200,
                json={
                    "id": "5ac5d72b-2ac9-4f1c-9d13-b4ad43ec9c0e",
                    "email": "agent@example.com",
                },
            )
        return httpx.Response(404, json={"message": "not found"})

    auth = SupabaseAuthClient(
        project_url="https://project.supabase.co",
        anon_key="test-anon-key",
        transport=httpx.MockTransport(auth_handler),
    )
    service = StaffAuthenticationService(database=database, auth=auth)
    telegram_id = 7001
    async with database.sessions() as session:
        session.add(
            StaffMember(
                id=str(uuid4()),
                email="agent@example.com",
                display_name="Support Agent",
                role="support",
                is_active=True,
            )
        )
        await session.commit()

    try:
        sent = await service.request_login(
            telegram_user_id=telegram_id, email="AGENT@example.com"
        )
        match = re.search(r"/staff verify ([A-Za-z0-9_-]+) <6-digit-code>", sent)
        assert match is not None
        result = await service.verify_login(
            telegram_user_id=telegram_id, challenge=match.group(1), code="123456"
        )
        assert "Signed in as Support Agent" in result
        assert [request.url.path.rsplit("/", 1)[-1] for request in requests] == [
            "otp",
            "verify",
            "user",
        ]
        async with database.sessions() as session:
            staff = await ConversationRepository(session).get_active_staff(telegram_id)
            assert staff is not None
            assert staff.auth_user_id == "5ac5d72b-2ac9-4f1c-9d13-b4ad43ec9c0e"
            assert await session.scalar(select(StaffSession.id)) is not None
        assert await service.logout(telegram_id) == "You have been signed out of the staff portal."
        async with database.sessions() as session:
            assert await ConversationRepository(session).get_active_staff(telegram_id) is None
    finally:
        await database.close()


@pytest.mark.asyncio
async def test_unprovisioned_email_does_not_send_auth_otp():
    database = Database("sqlite+aiosqlite:///:memory:")
    await database.initialize()
    requests = []
    auth = SupabaseAuthClient(
        project_url="https://project.supabase.co",
        anon_key="test-anon-key",
        transport=httpx.MockTransport(
            lambda request: (requests.append(request) or httpx.Response(200, json={}))
        ),
    )
    service = StaffAuthenticationService(database=database, auth=auth)
    try:
        response = await service.request_login(
            telegram_user_id=7002, email="unknown@example.com"
        )
        assert "If that email belongs" in response
        assert requests == []
    finally:
        await database.close()

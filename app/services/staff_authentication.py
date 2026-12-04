import hashlib
import secrets
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from sqlalchemy import select, update

from app.db.database import Database
from app.db.models import StaffLoginChallenge, StaffMember, StaffSession
from app.integrations.supabase_auth import SupabaseAuthClient, SupabaseAuthError


class StaffLoginError(RuntimeError):
    """A staff login or Telegram pairing request could not be completed."""


class StaffAuthenticationService:
    CHALLENGE_TTL = timedelta(minutes=10)
    SESSION_TTL = timedelta(hours=12)

    def __init__(self, *, database: Database, auth: SupabaseAuthClient) -> None:
        self._database = database
        self._auth = auth

    @staticmethod
    def _hash(value: str) -> str:
        return hashlib.sha256(value.encode("utf-8")).hexdigest()

    async def request_login(self, *, telegram_user_id: int, email: str) -> str:
        normalized = email.strip().lower()
        if len(normalized) > 320 or "@" not in normalized:
            raise StaffLoginError("Enter a valid work email address.")
        async with self._database.sessions() as session:
            staff = await session.scalar(
                select(StaffMember).where(
                    StaffMember.email == normalized, StaffMember.is_active.is_(True)
                )
            )
            if staff is None:
                # Keep responses indistinguishable for unknown and inactive accounts.
                return "If that email belongs to an active provisioned staff account, a code will be sent."
            try:
                await self._auth.send_email_otp(normalized)
            except SupabaseAuthError as exc:
                raise StaffLoginError("Could not send the email code. Please wait and try again.") from exc
            challenge = secrets.token_urlsafe(24)
            session.add(
                StaffLoginChallenge(
                    id=str(uuid4()),
                    staff_id=staff.id,
                    telegram_user_id=telegram_user_id,
                    challenge_hash=self._hash(challenge),
                    expires_at=datetime.now(UTC) + self.CHALLENGE_TTL,
                )
            )
            await session.commit()
        return (
            "A sign-in code was requested for that work email. "
            f"Reply with /staff verify {challenge} <6-digit-code>. "
            "The pairing request expires in 10 minutes."
        )

    async def verify_login(
        self, *, telegram_user_id: int, challenge: str, code: str
    ) -> str:
        if not code.isdigit() or len(code) != 6:
            raise StaffLoginError("The email code must contain exactly six digits.")
        now = datetime.now(UTC)
        async with self._database.sessions() as session:
            login = await session.scalar(
                select(StaffLoginChallenge).where(
                    StaffLoginChallenge.challenge_hash == self._hash(challenge),
                    StaffLoginChallenge.telegram_user_id == telegram_user_id,
                    StaffLoginChallenge.consumed_at.is_(None),
                    StaffLoginChallenge.expires_at > now,
                )
            )
            if login is None:
                raise StaffLoginError("That pairing request is invalid or expired. Start again with /staff login <email>.")
            staff = await session.get(StaffMember, login.staff_id)
            if staff is None or not staff.is_active or not staff.email:
                raise StaffLoginError("This staff account is inactive or unavailable.")
            try:
                identity = await self._auth.verify_email_otp(staff.email, code)
            except SupabaseAuthError as exc:
                raise StaffLoginError("The email code is invalid or expired.") from exc
            if identity["email"] != staff.email.strip().lower():
                raise StaffLoginError("The verified email does not match this staff account.")
            if staff.auth_user_id and staff.auth_user_id != identity["user_id"]:
                raise StaffLoginError("This email identity is not linked to the provisioned staff account.")
            other = await session.scalar(
                select(StaffMember).where(
                    StaffMember.telegram_user_id == telegram_user_id,
                    StaffMember.id != staff.id,
                )
            )
            if other is not None:
                raise StaffLoginError("This Telegram account is already paired to another staff account.")
            staff.auth_user_id = identity["user_id"]
            staff.telegram_user_id = telegram_user_id
            login.consumed_at = now
            await session.execute(
                update(StaffSession)
                .where(StaffSession.staff_id == staff.id, StaffSession.revoked_at.is_(None))
                .values(revoked_at=now)
            )
            session.add(
                StaffSession(
                    id=str(uuid4()),
                    staff_id=staff.id,
                    token_hash=self._hash(secrets.token_urlsafe(32)),
                    created_at=now,
                    last_seen_at=now,
                    expires_at=now + self.SESSION_TTL,
                )
            )
            await session.commit()
        return f"Signed in as {staff.display_name}. Your Telegram staff session is active for 12 hours."

    async def logout(self, telegram_user_id: int) -> str:
        now = datetime.now(UTC)
        async with self._database.sessions() as session:
            staff = await session.scalar(
                select(StaffMember).where(StaffMember.telegram_user_id == telegram_user_id)
            )
            if staff is None:
                return "No linked staff session was found."
            await session.execute(
                update(StaffSession)
                .where(StaffSession.staff_id == staff.id, StaffSession.revoked_at.is_(None))
                .values(revoked_at=now)
            )
            await session.commit()
        return "You have been signed out of the staff portal."


    async def handle_telegram_command(self, *, telegram_user_id: int, command_text: str) -> str:
        parts = command_text.strip().split()
        if len(parts) < 2 or parts[0].split("@", maxsplit=1)[0].lower() != "/staff":
            return "Use /staff login <work-email>, /staff verify <challenge> <code>, or /staff logout."
        action = parts[1].lower()
        if action == "login":
            if len(parts) != 3:
                return "Usage: /staff login <work-email>"
            return await self.request_login(telegram_user_id=telegram_user_id, email=parts[2])
        if action == "verify":
            if len(parts) != 4:
                return "Usage: /staff verify <challenge> <6-digit-code>"
            return await self.verify_login(
                telegram_user_id=telegram_user_id, challenge=parts[2], code=parts[3]
            )
        if action == "logout":
            if len(parts) != 2:
                return "Usage: /staff logout"
            return await self.logout(telegram_user_id)
        return "Use /staff login <work-email>, /staff verify <challenge> <code>, or /staff logout."

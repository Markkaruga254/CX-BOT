import base64
import hashlib
import hmac
import secrets
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from sqlalchemy import func, select, update

from app.db.database import Database
from app.db.models import AuditEvent, StaffLoginChallenge, StaffMember, StaffSession
from app.integrations.supabase_auth import SupabaseAuthClient, SupabaseAuthError


class StaffLoginError(RuntimeError):
    """A staff login or Telegram pairing request could not be completed."""


class StaffAuthenticationService:
    CHALLENGE_TTL = timedelta(minutes=10)
    SESSION_TTL = timedelta(hours=12)
    PASSWORD_ITERATIONS = 310_000
    MAX_PASSWORD_ATTEMPTS = 5

    def __init__(
        self,
        *,
        database: Database,
        auth: SupabaseAuthClient | None,
        demo_password_auth: bool = False,
    ) -> None:
        self._database = database
        self._auth = auth
        self._demo_password_auth = demo_password_auth
        if not demo_password_auth and auth is None:
            raise ValueError("Supabase Auth is required when demo password login is disabled")

    @staticmethod
    def _hash(value: str) -> str:
        return hashlib.sha256(value.encode("utf-8")).hexdigest()

    @classmethod
    def hash_demo_password(cls, password: str, *, salt: bytes | None = None) -> str:
        if len(password) < 12:
            raise ValueError("Demo passwords must contain at least 12 characters.")
        salt = salt or secrets.token_bytes(16)
        digest = hashlib.pbkdf2_hmac(
            "sha256", password.encode("utf-8"), salt, cls.PASSWORD_ITERATIONS
        )
        def encode(value: bytes) -> str:
            return base64.urlsafe_b64encode(value).decode("ascii").rstrip("=")

        return f"pbkdf2_sha256${cls.PASSWORD_ITERATIONS}${encode(salt)}${encode(digest)}"

    @classmethod
    def _verify_demo_password(cls, password: str, stored_hash: str | None) -> bool:
        if not stored_hash:
            return False
        try:
            algorithm, iterations_text, salt_text, digest_text = stored_hash.split("$", 3)
            if algorithm != "pbkdf2_sha256":
                return False
            iterations = int(iterations_text)
            if iterations < 200_000 or iterations > 1_000_000:
                return False
            def decode(value: str) -> bytes:
                return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))

            salt = decode(salt_text)
            expected = decode(digest_text)
            actual = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
            return hmac.compare_digest(actual, expected)
        except (ValueError, TypeError):
            return False

    async def request_login(self, *, telegram_user_id: int, email: str) -> str:
        normalized = email.strip().lower()
        if len(normalized) > 320 or "@" not in normalized:
            raise StaffLoginError("Enter a valid work email address.")
        async with self._database.sessions() as session:
            now = datetime.now(UTC)
            if self._demo_password_auth:
                recent_failures = await session.scalar(
                    select(func.coalesce(func.sum(StaffLoginChallenge.failed_attempts), 0)).where(
                        StaffLoginChallenge.telegram_user_id == telegram_user_id,
                        StaffLoginChallenge.created_at > now - timedelta(hours=1),
                    )
                )
                if recent_failures >= self.MAX_PASSWORD_ATTEMPTS * 2:
                    return (
                        "If that email belongs to an active provisioned staff account, "
                        "a demo sign-in request is ready. Try again later."
                    )
            staff = await session.scalar(
                select(StaffMember).where(
                    StaffMember.email == normalized, StaffMember.is_active.is_(True)
                )
            )
            if staff is not None:
                if self._demo_password_auth:
                    if not staff.auth_user_id:
                        return (
                            "If that email belongs to an active provisioned staff account, "
                            "a demo sign-in request is ready. Use /staff verify <password>. "
                            "The pairing request expires in 10 minutes."
                        )
                else:
                    try:
                        await self._auth.send_email_otp(normalized)
                    except SupabaseAuthError:
                        return (
                            "If that email belongs to an active provisioned staff account, "
                            "a sign-in code has been sent. Use /staff verify <6-digit-code>. "
                            "The pairing request expires in 10 minutes."
                        )
                await session.execute(
                    update(StaffLoginChallenge)
                    .where(
                        StaffLoginChallenge.telegram_user_id == telegram_user_id,
                        StaffLoginChallenge.consumed_at.is_(None),
                    )
                    .values(consumed_at=now)
                )
                session.add(
                    StaffLoginChallenge(
                        id=str(uuid4()),
                        staff_id=staff.id,
                        telegram_user_id=telegram_user_id,
                        challenge_hash=self._hash(secrets.token_urlsafe(24)),
                        expires_at=now + self.CHALLENGE_TTL,
                    )
                )
                await session.commit()
        if self._demo_password_auth:
            return (
                "If that email belongs to an active provisioned staff account, "
                "a demo sign-in request is ready. Use /staff verify <password>. "
                "The pairing request expires in 10 minutes."
            )
        return (
            "If that email belongs to an active provisioned staff account, "
            "a sign-in code has been sent. Use /staff verify <6-digit-code>. "
            "The pairing request expires in 10 minutes."
        )

    async def verify_login(self, *, telegram_user_id: int, code: str) -> str:
        if not self._demo_password_auth and (not code.isdigit() or len(code) != 6):
            raise StaffLoginError("The email code must contain exactly six digits.")
        if self._demo_password_auth and not 12 <= len(code) <= 256:
            raise StaffLoginError("The assigned password is invalid.")
        now = datetime.now(UTC)
        async with self._database.sessions() as session:
            login = await session.scalar(
                select(StaffLoginChallenge)
                .where(
                    StaffLoginChallenge.telegram_user_id == telegram_user_id,
                    StaffLoginChallenge.consumed_at.is_(None),
                    StaffLoginChallenge.expires_at > now,
                )
                .order_by(StaffLoginChallenge.created_at.desc())
                .limit(1)
                .with_for_update()
            )
            if login is None:
                raise StaffLoginError(
                    "No valid sign-in request was found. Start again with /staff login <email>."
                )
            staff = await session.get(StaffMember, login.staff_id)
            if staff is None or not staff.is_active or not staff.email:
                raise StaffLoginError("This staff account is inactive or unavailable.")

            if self._demo_password_auth:
                if not staff.auth_user_id:
                    raise StaffLoginError("This staff identity has not been provisioned.")
                if not self._verify_demo_password(code, staff.password_hash):
                    login.failed_attempts += 1
                    if login.failed_attempts >= self.MAX_PASSWORD_ATTEMPTS:
                        login.consumed_at = now
                    await session.commit()
                    raise StaffLoginError(
                        "The assigned password is incorrect or the sign-in request has expired."
                    )
                authentication_method = "staging_demo_password"
            else:
                try:
                    identity = await self._auth.verify_email_otp(staff.email, code)
                except SupabaseAuthError as exc:
                    raise StaffLoginError("The email code is invalid or expired.") from exc
                if identity["email"] != staff.email.strip().lower():
                    raise StaffLoginError("The verified email does not match this staff account.")
                if staff.auth_user_id and staff.auth_user_id != identity["user_id"]:
                    raise StaffLoginError(
                        "This email identity is not linked to the provisioned staff account."
                    )
                staff.auth_user_id = identity["user_id"]
                authentication_method = "supabase_email_otp"

            other = await session.scalar(
                select(StaffMember).where(
                    StaffMember.telegram_user_id == telegram_user_id,
                    StaffMember.id != staff.id,
                )
            )
            if other is not None:
                raise StaffLoginError(
                    "This Telegram account is already paired to another staff account."
                )
            staff.telegram_user_id = telegram_user_id
            login.consumed_at = now
            await session.execute(
                update(StaffSession)
                .where(
                    StaffSession.staff_id == staff.id,
                    StaffSession.revoked_at.is_(None),
                )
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
            session.add(
                AuditEvent(
                    id=str(uuid4()),
                    actor_type="staff",
                    actor_staff_id=staff.id,
                    action="staff.session_created",
                    entity_type="staff_member",
                    entity_id=staff.id,
                    after_state={"session_expires_at": (now + self.SESSION_TTL).isoformat()},
                    metadata_json={"authentication": authentication_method},
                )
            )
            await session.commit()
        return (
            f"Signed in as {staff.display_name}. "
            "Your Telegram staff session is active for 12 hours."
        )

    async def logout(self, telegram_user_id: int) -> str:
        now = datetime.now(UTC)
        async with self._database.sessions() as session:
            staff = await session.scalar(
                select(StaffMember).where(
                    StaffMember.telegram_user_id == telegram_user_id
                )
            )
            if staff is None:
                return "No linked staff session was found."
            await session.execute(
                update(StaffSession)
                .where(
                    StaffSession.staff_id == staff.id,
                    StaffSession.revoked_at.is_(None),
                )
                .values(revoked_at=now)
            )
            session.add(
                AuditEvent(
                    id=str(uuid4()),
                    actor_type="staff",
                    actor_staff_id=staff.id,
                    action="staff.sessions_revoked",
                    entity_type="staff_member",
                    entity_id=staff.id,
                    after_state={"revoked_at": now.isoformat()},
                    metadata_json={"reason": "telegram_logout"},
                )
            )
            await session.commit()
        return "You have been signed out of the staff portal."

    async def handle_telegram_command(
        self, *, telegram_user_id: int, command_text: str
    ) -> str:
        parts = command_text.strip().split()
        credential = "password" if self._demo_password_auth else "6-digit-code"
        help_text = (
            f"Use /staff login <work-email>, /staff verify <{credential}>, "
            "or /staff logout."
        )
        if len(parts) < 2 or parts[0].split("@", maxsplit=1)[0].lower() != "/staff":
            return help_text
        action = parts[1].lower()
        if action == "login":
            if len(parts) != 3:
                return "Usage: /staff login <work-email>"
            return await self.request_login(
                telegram_user_id=telegram_user_id, email=parts[2]
            )
        if action == "verify":
            if len(parts) != 3:
                return f"Usage: /staff verify <{credential}>"
            return await self.verify_login(
                telegram_user_id=telegram_user_id, code=parts[2]
            )
        if action == "logout":
            if len(parts) != 2:
                return "Usage: /staff logout"
            return await self.logout(telegram_user_id)
        return help_text

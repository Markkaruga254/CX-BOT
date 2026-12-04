from typing import Any

import httpx


class SupabaseAuthError(RuntimeError):
    """A passwordless staff authentication request failed."""


class SupabaseAuthClient:
    """Minimal server-side Supabase Auth REST client; never expose the key to Telegram."""

    def __init__(
        self,
        *,
        project_url: str,
        anon_key: str,
        timeout: float = 10.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        if not project_url.strip() or not anon_key.strip():
            raise ValueError("Supabase Auth URL and anon key are required")
        self._base_url = project_url.rstrip("/")
        self._anon_key = anon_key
        self._timeout = timeout
        self._transport = transport

    async def _request(
        self, method: str, path: str, *, json: dict | None = None, token: str | None = None
    ) -> dict[str, Any]:
        headers = {"apikey": self._anon_key}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        async with httpx.AsyncClient(
            timeout=self._timeout, transport=self._transport
        ) as client:
            response = await client.request(
                method, f"{self._base_url}/auth/v1/{path}", headers=headers, json=json
            )
        try:
            payload = response.json()
        except ValueError:
            payload = {}
        if response.is_error:
            # Do not include submitted OTPs, tokens, or raw response bodies in errors.
            message = payload.get("msg") or payload.get("message") or "Authentication failed"
            raise SupabaseAuthError(str(message)[:200])
        return payload if isinstance(payload, dict) else {}

    async def send_email_otp(self, email: str) -> None:
        await self._request(
            "POST", "otp", json={"email": email, "create_user": False}
        )

    async def verify_email_otp(self, email: str, code: str) -> dict[str, Any]:
        payload = await self._request(
            "POST", "verify", json={"email": email, "token": code, "type": "email"}
        )
        access_token = payload.get("access_token")
        if not access_token:
            raise SupabaseAuthError("Email verification did not return a session")
        user = await self._request("GET", "user", token=access_token)
        user_id = user.get("id")
        verified_email = user.get("email")
        if not user_id or not verified_email:
            raise SupabaseAuthError("Verified account details were incomplete")
        return {"user_id": str(user_id), "email": str(verified_email).strip().lower()}

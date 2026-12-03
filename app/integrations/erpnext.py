import json
from typing import Any
from urllib.parse import quote

import httpx


class ERPNextConfigurationError(RuntimeError):
    pass


class ERPNextResponseError(RuntimeError):
    pass


class ERPNextClient:
    """Least-privilege ERPNext REST client for the CX-BOT CRM workflows.

    Only explicitly supported DocTypes can be accessed. Credentials remain in
    the Authorization header and are never included in returned values.
    """

    ALLOWED_DOCTYPES = frozenset({"Lead", "Opportunity", "ToDo", "Communication", "Contact"})

    def __init__(
        self,
        base_url: str,
        api_key: str,
        api_secret: str,
        timeout: float = 15.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        normalized_url = base_url.rstrip("/")
        if not normalized_url.startswith("https://"):
            raise ERPNextConfigurationError(
                "ERPNext must use HTTPS outside local development"
            )
        if not api_key.strip() or not api_secret.strip():
            raise ERPNextConfigurationError("ERPNext API credentials cannot be empty")
        self._base_url = normalized_url
        self._authorization = f"token {api_key}:{api_secret}"
        self._timeout = timeout
        self._transport = transport

    def _resource_url(self, doctype: str, name: str | None = None) -> str:
        if doctype not in self.ALLOWED_DOCTYPES:
            raise ValueError(f"ERPNext DocType is not permitted: {doctype}")
        path = f"{self._base_url}/api/resource/{quote(doctype, safe='')}"
        if name is not None:
            path += f"/{quote(name, safe='')}"
        return path

    async def _request(self, method: str, url: str, **kwargs: Any) -> dict[str, Any]:
        async with httpx.AsyncClient(
            timeout=self._timeout, transport=self._transport
        ) as client:
            response = await client.request(
                method,
                url,
                headers={"Authorization": self._authorization},
                **kwargs,
            )
            response.raise_for_status()
            try:
                payload = response.json()
            except ValueError as exc:
                raise ERPNextResponseError("ERPNext returned invalid JSON") from exc
        if not isinstance(payload, dict) or "data" not in payload:
            raise ERPNextResponseError("ERPNext response did not contain a data field")
        return payload

    async def get_doc(self, doctype: str, name: str) -> dict[str, Any]:
        payload = await self._request("GET", self._resource_url(doctype, name))
        if not isinstance(payload["data"], dict):
            raise ERPNextResponseError("ERPNext document response was not an object")
        return payload["data"]

    async def list_docs(
        self,
        doctype: str,
        *,
        fields: list[str] | None = None,
        filters: list[list[Any]] | None = None,
        limit_page_length: int = 20,
    ) -> list[dict[str, Any]]:
        if not 1 <= limit_page_length <= 100:
            raise ValueError("ERPNext page length must be between 1 and 100")
        params: dict[str, str | int] = {"limit_page_length": limit_page_length}
        if fields is not None:
            params["fields"] = json.dumps(fields)
        if filters is not None:
            params["filters"] = json.dumps(filters)
        payload = await self._request("GET", self._resource_url(doctype), params=params)
        if not isinstance(payload["data"], list):
            raise ERPNextResponseError("ERPNext list response was not an array")
        return payload["data"]

    async def create_doc(self, doctype: str, values: dict[str, Any]) -> dict[str, Any]:
        if not values:
            raise ValueError("ERPNext document values cannot be empty")
        payload = await self._request(
            "POST", self._resource_url(doctype), json=values
        )
        if not isinstance(payload["data"], dict):
            raise ERPNextResponseError("ERPNext create response was not an object")
        return payload["data"]

    async def update_doc(
        self, doctype: str, name: str, values: dict[str, Any]
    ) -> dict[str, Any]:
        if not values:
            raise ValueError("ERPNext update values cannot be empty")
        payload = await self._request(
            "PUT", self._resource_url(doctype, name), json=values
        )
        if not isinstance(payload["data"], dict):
            raise ERPNextResponseError("ERPNext update response was not an object")
        return payload["data"]

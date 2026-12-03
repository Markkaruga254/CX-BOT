import json
from urllib.parse import quote

import httpx


class ERPNextConfigurationError(RuntimeError):
    pass


class ERPNextClient:
    """Small authenticated ERPNext REST client; credentials stay server-side."""

    def __init__(self, base_url: str, api_key: str, api_secret: str, timeout: float = 15.0):
        normalized_url = base_url.rstrip("/")
        if not normalized_url.startswith("https://"):
            raise ERPNextConfigurationError("ERPNext must use HTTPS outside local development")
        self._base_url = normalized_url
        self._authorization = f"token {api_key}:{api_secret}"
        self._timeout = timeout

    async def get_doc(self, doctype: str, name: str) -> dict:
        url = f"{self._base_url}/api/resource/{quote(doctype, safe='')}/{quote(name, safe='')}"
        async with httpx.AsyncClient(timeout=self._timeout) as client:
            response = await client.get(url, headers={"Authorization": self._authorization})
            response.raise_for_status()
            payload = response.json()
        return payload["data"]

    async def list_docs(
        self,
        doctype: str,
        *,
        fields: list[str] | None = None,
        filters: list[list[str]] | None = None,
        limit_page_length: int = 20,
    ) -> list[dict]:
        params: dict[str, str | int] = {"limit_page_length": limit_page_length}
        if fields is not None:
            params["fields"] = json.dumps(fields)
        if filters is not None:
            params["filters"] = json.dumps(filters)
        url = f"{self._base_url}/api/resource/{quote(doctype, safe='')}"
        async with httpx.AsyncClient(timeout=self._timeout) as client:
            response = await client.get(
                url,
                params=params,
                headers={"Authorization": self._authorization},
            )
            response.raise_for_status()
            payload = response.json()
        return payload["data"]

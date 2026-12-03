import json

import httpx
import pytest

from app.integrations.erpnext import (
    ERPNextClient,
    ERPNextConfigurationError,
    ERPNextResponseError,
)


def make_client(handler):
    return ERPNextClient(
        "https://erp.example.com/",
        "integration-key",
        "integration-secret",
        transport=httpx.MockTransport(handler),
    )


def test_erpnext_requires_https_and_credentials():
    with pytest.raises(ERPNextConfigurationError):
        ERPNextClient("http://erp.example.com", "key", "secret")
    with pytest.raises(ERPNextConfigurationError):
        ERPNextClient("https://erp.example.com", "", "secret")


@pytest.mark.asyncio
async def test_list_docs_encodes_filters_and_uses_token_auth():
    async def handler(request):
        assert request.url.path == "/api/resource/Lead"
        assert request.headers["Authorization"] == "token integration-key:integration-secret"
        assert json.loads(request.url.params["fields"]) == ["name", "status"]
        assert json.loads(request.url.params["filters"]) == [["status", "=", "Lead"]]
        return httpx.Response(200, json={"data": [{"name": "CRM-LEAD-0001"}]})

    client = make_client(handler)
    result = await client.list_docs(
        "Lead",
        fields=["name", "status"],
        filters=[["status", "=", "Lead"]],
        limit_page_length=10,
    )
    assert result == [{"name": "CRM-LEAD-0001"}]


@pytest.mark.asyncio
async def test_get_doc_quotes_document_name():
    async def handler(request):
        assert request.url.raw_path == b"/api/resource/Lead/LEAD%2F001"
        return httpx.Response(200, json={"data": {"name": "LEAD/001"}})

    assert await make_client(handler).get_doc("Lead", "LEAD/001") == {
        "name": "LEAD/001"
    }


@pytest.mark.asyncio
async def test_create_and_update_doc_use_expected_http_methods():
    calls = []

    async def handler(request):
        calls.append((request.method, json.loads(request.content)))
        return httpx.Response(200, json={"data": {"name": "CRM-LEAD-0001"}})

    client = make_client(handler)
    await client.create_doc("Lead", {"lead_name": "Amina"})
    await client.update_doc("Lead", "CRM-LEAD-0001", {"status": "Open"})
    assert calls == [
        ("POST", {"lead_name": "Amina"}),
        ("PUT", {"status": "Open"}),
    ]


@pytest.mark.asyncio
async def test_rejects_unapproved_doctypes_and_oversized_lists():
    client = make_client(lambda request: httpx.Response(200, json={"data": []}))
    with pytest.raises(ValueError, match="not permitted"):
        await client.list_docs("User")
    with pytest.raises(ValueError, match="between 1 and 100"):
        await client.list_docs("Lead", limit_page_length=101)


@pytest.mark.asyncio
async def test_rejects_malformed_erpnext_payload():
    client = make_client(lambda request: httpx.Response(200, json={"message": "ok"}))
    with pytest.raises(ERPNextResponseError):
        await client.list_docs("Lead")

import pytest

from app.integrations.erpnext import ERPNextClient, ERPNextConfigurationError


def test_erpnext_requires_https() -> None:
    with pytest.raises(ERPNextConfigurationError):
        ERPNextClient("http://erp.example.com", "key", "secret")


def test_erpnext_accepts_https() -> None:
    client = ERPNextClient("https://erp.example.com/", "key", "secret")
    assert client._base_url == "https://erp.example.com"

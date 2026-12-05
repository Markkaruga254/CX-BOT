import pytest
from pydantic import SecretStr

import app.agent.provider as provider_module
from app.config import Settings


def test_developer_api_client_uses_bounded_request_policy(monkeypatch):
    captured = {}

    def fake_client(**kwargs):
        captured.update(kwargs)
        return object()

    monkeypatch.setattr(provider_module.genai, "Client", fake_client)
    settings = Settings(
        _env_file=None,
        gemini_api_key=SecretStr("test-key"),
        gemini_retry_attempts=2,
        gemini_request_timeout_ms=20000,
    )

    provider_module.GeminiQualificationProvider(settings)

    assert captured["api_key"] == "test-key"
    assert captured["http_options"].timeout == 20000
    assert captured["http_options"].retry_options.attempts == 2
    assert captured["http_options"].retry_options.max_delay == 2.0


def test_vertex_ai_client_uses_project_global_endpoint_and_adc(monkeypatch):
    captured = {}

    def fake_client(**kwargs):
        captured.update(kwargs)
        return object()

    monkeypatch.setattr(provider_module.genai, "Client", fake_client)
    settings = Settings(
        _env_file=None,
        gemini_provider="vertex_ai",
        google_cloud_project="cxbot-staging-project",
        google_cloud_location="global",
    )

    provider_module.GeminiQualificationProvider(settings)

    assert captured["vertexai"] is True
    assert captured["project"] == "cxbot-staging-project"
    assert captured["location"] == "global"
    assert "api_key" not in captured


def test_vertex_ai_requires_a_project_id():
    settings = Settings(_env_file=None, gemini_provider="vertex_ai")

    with pytest.raises(ValueError, match="GOOGLE_CLOUD_PROJECT"):
        provider_module.GeminiQualificationProvider(settings)

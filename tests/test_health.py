from fastapi.testclient import TestClient

from app.main import app


def test_root_endpoint_identifies_service() -> None:
    with TestClient(app) as client:
        response = client.get("/")

    assert response.status_code == 200
    assert response.json() == {
        "service": "CX-BOT",
        "status": "online",
        "health": "/health",
        "readiness": "/ready",
    }


def test_health_endpoint_returns_ok() -> None:
    with TestClient(app) as client:
        response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_readiness_endpoint_does_not_claim_ready_without_agent_runtime() -> None:
    with TestClient(app) as client:
        response = client.get("/ready")

    assert response.status_code == 503
    assert response.json()["detail"] in {
        "Telegram agent is disabled",
        "Telegram agent runtime is not fully initialized",
    }

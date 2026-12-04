import httpx
import pytest
from fastapi import FastAPI

from app.api.tasks import router as tasks_router
from app.config import Settings


class FakeProcessor:
    def __init__(self, error=None):
        self.update_ids = []
        self.error = error

    async def process_update(self, update_id):
        self.update_ids.append(update_id)
        if self.error:
            raise self.error


@pytest.mark.asyncio
async def test_internal_worker_requires_cloud_tasks_bearer_token(monkeypatch):
    import app.api.tasks as task_module

    monkeypatch.setattr(
        task_module,
        "get_settings",
        lambda: Settings(
            _env_file=None,
            telegram_task_service_account_email="tasks@example.iam.gserviceaccount.com",
            telegram_task_oidc_audience="https://cxbot-abc.a.run.app",
        ),
    )
    app = FastAPI()
    app.include_router(tasks_router)
    app.state.telegram_processor = FakeProcessor()

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.post(
            "/internal/tasks/telegram", json={"update_id": "123"}
        )

    assert response.status_code == 401
    assert app.state.telegram_processor.update_ids == []


@pytest.mark.asyncio
async def test_internal_worker_verifies_identity_then_processes_task(monkeypatch):
    import app.api.tasks as task_module

    settings = Settings(
        _env_file=None,
        telegram_task_service_account_email="tasks@example.iam.gserviceaccount.com",
        telegram_task_oidc_audience="https://cxbot-abc.a.run.app",
    )
    monkeypatch.setattr(task_module, "get_settings", lambda: settings)
    verified = []

    def verify(token, *, audience, service_account_email):
        verified.append((token, audience, service_account_email))

    monkeypatch.setattr(task_module, "verify_cloud_tasks_oidc_token", verify)
    app = FastAPI()
    app.include_router(tasks_router)
    processor = FakeProcessor()
    app.state.telegram_processor = processor

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.post(
            "/internal/tasks/telegram",
            json={"update_id": "123"},
            headers={"Authorization": "Bearer signed-google-token"},
        )

    assert response.status_code == 200
    assert processor.update_ids == ["123"]
    assert verified == [
        (
            "signed-google-token",
            "https://cxbot-abc.a.run.app",
            "tasks@example.iam.gserviceaccount.com",
        )
    ]


@pytest.mark.asyncio
async def test_worker_returns_retryable_status_when_update_is_already_claimed(monkeypatch):
    import app.api.tasks as task_module
    from app.agent.telegram_processor import UpdateAlreadyProcessing

    monkeypatch.setattr(
        task_module,
        "get_settings",
        lambda: Settings(
            _env_file=None,
            telegram_task_service_account_email="tasks@example.iam.gserviceaccount.com",
            telegram_task_oidc_audience="https://cxbot-abc.a.run.app",
        ),
    )
    monkeypatch.setattr(task_module, "verify_cloud_tasks_oidc_token", lambda *args, **kwargs: None)
    app = FastAPI()
    app.include_router(tasks_router)
    app.state.telegram_processor = FakeProcessor(UpdateAlreadyProcessing("busy"))

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.post(
            "/internal/tasks/telegram",
            json={"update_id": "123"},
            headers={"Authorization": "Bearer signed-google-token"},
        )

    assert response.status_code == 503


def test_oidc_verifier_rejects_unexpected_service_account(monkeypatch):
    import app.api.tasks as task_module

    monkeypatch.setattr(
        task_module.id_token,
        "verify_oauth2_token",
        lambda *args, **kwargs: {
            "email": "attacker@example.com",
            "email_verified": True,
        },
    )

    with pytest.raises(ValueError, match="configured task service account"):
        task_module.verify_cloud_tasks_oidc_token(
            "signed-token",
            audience="https://cxbot-abc.a.run.app",
            service_account_email="tasks@example.iam.gserviceaccount.com",
        )

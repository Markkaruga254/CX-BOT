import json

import pytest
from google.api_core.exceptions import AlreadyExists
from google.cloud import tasks_v2

from app.integrations.cloud_tasks import CloudTasksQueue


class FakeTasksClient:
    def __init__(self):
        self.requests = []
        self.already_exists = False

    def queue_path(self, project, location, queue):
        return f"projects/{project}/locations/{location}/queues/{queue}"

    def create_task(self, *, request):
        if self.already_exists:
            raise AlreadyExists("task name already exists")
        self.requests.append(request)
        return request["task"]


@pytest.mark.asyncio
async def test_cloud_tasks_queue_creates_oidc_authenticated_deterministic_task():
    client = FakeTasksClient()
    queue = CloudTasksQueue(
        project="gcp-project",
        location="africa-south1",
        queue="telegram-inbox",
        target_url="https://cxbot-abc.a.run.app/internal/tasks/telegram",
        service_account_email="cxbot-tasks@example.iam.gserviceaccount.com",
        audience="https://cxbot-abc.a.run.app",
        client=client,
    )

    await queue.enqueue_telegram_update("12345")

    request = client.requests[0]
    task = request["task"]
    http_request = task["http_request"]
    assert request["parent"].endswith("/queues/telegram-inbox")
    assert task["name"].endswith("/tasks/telegram-update-12345")
    assert task["dispatch_deadline"] == {"seconds": 600}
    assert http_request["http_method"] == tasks_v2.HttpMethod.POST
    assert json.loads(http_request["body"]) == {"update_id": "12345"}
    assert http_request["oidc_token"] == {
        "service_account_email": "cxbot-tasks@example.iam.gserviceaccount.com",
        "audience": "https://cxbot-abc.a.run.app",
    }


@pytest.mark.asyncio
async def test_cloud_tasks_queue_treats_duplicate_task_name_as_success():
    client = FakeTasksClient()
    client.already_exists = True
    queue = CloudTasksQueue(
        project="gcp-project",
        location="africa-south1",
        queue="telegram-inbox",
        target_url="https://cxbot-abc.a.run.app/internal/tasks/telegram",
        service_account_email="cxbot-tasks@example.iam.gserviceaccount.com",
        audience="https://cxbot-abc.a.run.app",
        client=client,
    )

    await queue.enqueue_telegram_update("12345")
    assert client.requests == []


def test_cloud_tasks_rejects_non_https_target_or_audience():
    with pytest.raises(ValueError, match="HTTPS"):
        CloudTasksQueue(
            project="gcp-project",
            location="africa-south1",
            queue="telegram-inbox",
            target_url="http://localhost/internal/tasks/telegram",
            service_account_email="cxbot-tasks@example.iam.gserviceaccount.com",
            audience="https://cxbot-abc.a.run.app",
            client=FakeTasksClient(),
        )

import asyncio
import json

from google.api_core.exceptions import AlreadyExists
from google.cloud import tasks_v2


class CloudTasksQueue:
    """Enqueues uniquely named Telegram update tasks with Cloud Run OIDC auth."""

    def __init__(
        self,
        *,
        project: str,
        location: str,
        queue: str,
        target_url: str,
        service_account_email: str,
        audience: str,
        client: tasks_v2.CloudTasksClient | None = None,
    ) -> None:
        for value in (project, location, queue, target_url, service_account_email, audience):
            if not value or not value.strip():
                raise ValueError("Cloud Tasks configuration values cannot be empty")
        if not target_url.startswith("https://") or not audience.startswith("https://"):
            raise ValueError("Cloud Tasks target URL and OIDC audience must use HTTPS")

        self._client = client or tasks_v2.CloudTasksClient()
        self._parent = self._client.queue_path(project, location, queue)
        self._target_url = target_url
        self._service_account_email = service_account_email
        self._audience = audience

    async def enqueue_telegram_update(self, update_id: str) -> None:
        task_name = f"{self._parent}/tasks/telegram-update-{update_id}"
        task = {
            "name": task_name,
            "dispatch_deadline": {"seconds": 600},
            "http_request": {
                "http_method": tasks_v2.HttpMethod.POST,
                "url": self._target_url,
                "headers": {"Content-Type": "application/json"},
                "body": json.dumps({"update_id": update_id}).encode(),
                "oidc_token": {
                    "service_account_email": self._service_account_email,
                    "audience": self._audience,
                },
            },
        }
        try:
            await asyncio.to_thread(
                self._client.create_task,
                request={"parent": self._parent, "task": task},
            )
        except AlreadyExists:
            # Telegram may redeliver the same update. The deterministic task name
            # makes duplicate enqueue attempts safe while Cloud Tasks retains the name.
            return

# Cloud Tasks setup for CX-BOT

This configures the asynchronous Telegram intake path in the GCP project `gdp-event-2igbn5`. Use a staging Cloud Run service first. The current Telegram agent uses `MockCRM` and intentionally refuses to start when `APP_ENV=production`.

## 1. Confirm a Cloud Tasks location

Cloud Tasks location is configured independently from the Cloud Run and Vertex AI locations. List supported locations and choose one suitable for the deployed service:

```bash
gcloud config set project gdp-event-2igbn5
gcloud services enable cloudtasks.googleapis.com iam.googleapis.com run.googleapis.com
gcloud tasks locations list
```

Set the actual supported location returned by the command. Do not assume that the Cloud Run region is automatically a valid Cloud Tasks queue location.

```bash
export PROJECT_ID=gdp-event-2igbn5
export TASKS_LOCATION=<supported-cloud-tasks-location>
export QUEUE_NAME=telegram-inbox
export TASK_INVOKER_SA=cxbot-task-invoker
```

## 2. Create the queue and task identity

```bash
gcloud tasks queues create "$QUEUE_NAME" \
  --location="$TASKS_LOCATION" \
  --max-attempts=8 \
  --min-backoff=10s \
  --max-backoff=300s \
  --max-doublings=5 \
  --max-concurrent-dispatches=10 \
  --max-dispatches-per-second=5

gcloud iam service-accounts create "$TASK_INVOKER_SA" \
  --display-name="CX-BOT Cloud Tasks worker invoker"
```

Get the task identity email:

```bash
export TASK_INVOKER_EMAIL="$(gcloud iam service-accounts describe \
  "$TASK_INVOKER_SA@$PROJECT_ID.iam.gserviceaccount.com" \
  --format='value(email)')"
echo "$TASK_INVOKER_EMAIL"
```

## 3. Grant least-privilege permissions

Find the service account used by the Cloud Run API. Set it explicitly rather than using a personal account:

```bash
export RUNTIME_SA=<cloud-run-runtime-service-account-email>
export SERVICE_NAME=<staging-cloud-run-service-name>
export RUN_REGION=<cloud-run-region>
```

The Cloud Run runtime identity needs permission to enqueue tasks and to attach the dedicated task identity:

```bash
gcloud projects add-iam-policy-binding "$PROJECT_ID" \
  --member="serviceAccount:$RUNTIME_SA" \
  --role="roles/cloudtasks.enqueuer"

gcloud iam service-accounts add-iam-policy-binding "$TASK_INVOKER_EMAIL" \
  --member="serviceAccount:$RUNTIME_SA" \
  --role="roles/iam.serviceAccountUser"
```

The task identity needs Cloud Run Invoker on the target service:

```bash
gcloud run services add-iam-policy-binding "$SERVICE_NAME" \
  --region="$RUN_REGION" \
  --member="serviceAccount:$TASK_INVOKER_EMAIL" \
  --role="roles/run.invoker"
```

Cloud Tasks uses its Google-managed service agent to mint OIDC tokens for the task identity. Confirm the Cloud Tasks service agent exists and retains its `roles/cloudtasks.serviceAgent` role. Do not download or create a service-account key.

The app still validates the OIDC token's signature, audience, and exact service-account email in the internal task handler. The webhook may be public for Telegram, but the worker route must never be treated as public just because the service also accepts Telegram webhooks.

## 4. Configure the Cloud Run staging service

Get the deployed service URL:

```bash
export SERVICE_URL="$(gcloud run services describe "$SERVICE_NAME" \
  --region="$RUN_REGION" --format='value(status.url)')"
echo "$SERVICE_URL"
```

Set the non-secret task configuration on the staging service:

```bash
gcloud run services update "$SERVICE_NAME" \
  --region="$RUN_REGION" \
  --timeout=600 \
  --update-env-vars="TELEGRAM_AGENT_ENABLED=true,CLOUD_TASKS_LOCATION=$TASKS_LOCATION,CLOUD_TASKS_QUEUE=$QUEUE_NAME,TELEGRAM_TASK_TARGET_URL=$SERVICE_URL/internal/tasks/telegram,TELEGRAM_TASK_SERVICE_ACCOUNT_EMAIL=$TASK_INVOKER_EMAIL,TELEGRAM_TASK_OIDC_AUDIENCE=$SERVICE_URL"
```

Keep Telegram bot token, webhook secret, database URL, and any ERPNext credentials in Secret Manager. Do not paste secret values into shell history or commit them.

The current code blocks `APP_ENV=production` while the agent is backed by `MockCRM`. Do not bypass that guard. Once the ERPNext adapter, authorization checks, and outbound idempotency work are ready, we can make a separate production-readiness change.

## 5. Verify the queue and task delivery

```bash
gcloud tasks queues describe "$QUEUE_NAME" --location="$TASKS_LOCATION"
gcloud tasks queues list --location="$TASKS_LOCATION"
```

After deploying the code and setting the environment, send a controlled test message to the Telegram bot. Confirm all of the following:

1. The Telegram webhook returns HTTP 202 quickly with `status=queued`.
2. A task appears in Cloud Tasks and is dispatched to `/internal/tasks/telegram`.
3. Cloud Run logs show a successful worker request.
4. The conversation's task state changes from `pending` to `processed`.
5. A reply is sent to the Telegram chat and persisted in the message history.

If a task fails, inspect Cloud Tasks attempt details and Cloud Run logs before increasing retry counts. Keep queue dispatch rate bounded during the hackathon.

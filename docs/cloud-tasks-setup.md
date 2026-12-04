# Cloud Tasks setup for CX-BOT staging

This guide is for the active staging project only:

- GCP project: `gdp-event-avzbbp`
- Cloud Run service: `cxbot-staging`
- Cloud Run region: `africa-south1`
- Service URL: `https://cxbot-staging-975271317752.africa-south1.run.app`
- Runtime service account: `cxbot-runtime@gdp-event-avzbbp.iam.gserviceaccount.com`

Do not use the historical project `gdp-event-2igbn5` or any service-account names from the 3 December handoff snapshot.

The current staging deployment remains webhook-only. The code supports Cloud Tasks, Vertex AI qualification, and ERPNext-backed Lead creation, but `TELEGRAM_AGENT_ENABLED=false` must remain in place until the queue, IAM, secrets, and controlled test plan are verified.

## 1. Set the active project and confirm supported locations

```bash
gcloud config set project gdp-event-avzbbp
gcloud services enable cloudtasks.googleapis.com iam.googleapis.com run.googleapis.com aiplatform.googleapis.com secretmanager.googleapis.com
gcloud tasks locations list --project=gdp-event-avzbbp
```

Choose a location returned by the Cloud Tasks command. Do not assume `africa-south1` is supported just because Cloud Run uses it.

```bash
export PROJECT_ID=gdp-event-avzbbp
export SERVICE_NAME=cxbot-staging
export RUN_REGION=africa-south1
export RUNTIME_SA=cxbot-runtime@gdp-event-avzbbp.iam.gserviceaccount.com
export TASKS_LOCATION=<supported-location-from-the-command>
export QUEUE_NAME=telegram-inbox
export TASK_INVOKER_SA=cxbot-task-invoker
export TASK_INVOKER_EMAIL="$TASK_INVOKER_SA@$PROJECT_ID.iam.gserviceaccount.com"
export SERVICE_URL=https://cxbot-staging-975271317752.africa-south1.run.app
```

## 2. Create or verify the queue and dedicated task identity

Check whether the queue already exists before creating it:

```bash
gcloud tasks queues describe "$QUEUE_NAME" --location="$TASKS_LOCATION" --project="$PROJECT_ID"
```

If it does not exist, create it with bounded retries and dispatch rates:

```bash
gcloud tasks queues create "$QUEUE_NAME" \
  --location="$TASKS_LOCATION" \
  --project="$PROJECT_ID" \
  --max-attempts=8 \
  --min-backoff=10s \
  --max-backoff=300s \
  --max-doublings=5 \
  --max-concurrent-dispatches=10 \
  --max-dispatches-per-second=5
```

Check whether the task identity exists before creating it:

```bash
gcloud iam service-accounts describe "$TASK_INVOKER_EMAIL" --project="$PROJECT_ID"
```

If it does not exist:

```bash
gcloud iam service-accounts create "$TASK_INVOKER_SA" \
  --project="$PROJECT_ID" \
  --display-name="CX-BOT staging Cloud Tasks invoker"
```

## 3. Grant least-privilege IAM

The Cloud Run runtime identity needs permission to enqueue tasks and impersonate only the dedicated task identity:

```bash
gcloud projects add-iam-policy-binding "$PROJECT_ID" \
  --member="serviceAccount:$RUNTIME_SA" \
  --role="roles/cloudtasks.enqueuer"

gcloud iam service-accounts add-iam-policy-binding "$TASK_INVOKER_EMAIL" \
  --project="$PROJECT_ID" \
  --member="serviceAccount:$RUNTIME_SA" \
  --role="roles/iam.serviceAccountUser"
```

The task identity needs permission to invoke the staging Cloud Run service:

```bash
gcloud run services add-iam-policy-binding "$SERVICE_NAME" \
  --region="$RUN_REGION" \
  --project="$PROJECT_ID" \
  --member="serviceAccount:$TASK_INVOKER_EMAIL" \
  --role="roles/run.invoker"
```

Vertex AI requests use the Cloud Run runtime identity. Grant the minimum Vertex AI user role:

```bash
gcloud projects add-iam-policy-binding "$PROJECT_ID" \
  --member="serviceAccount:$RUNTIME_SA" \
  --role="roles/aiplatform.user"
```

Cloud Tasks uses its Google-managed service agent to mint OIDC tokens. Confirm the service agent retains `roles/cloudtasks.serviceAgent`; do not create or download a service-account key.

The internal worker independently validates the token signature, audience, and exact task service-account email. Do not make the worker route public or remove that check.

## 4. Attach ERPNext secrets without exposing values

The current staging service has only the database URL, Telegram bot token, and webhook secret attached. Before enabling the worker, provision these two secret names in the active project using the authorized secret-management workflow:

- `cxbot-erpnext-api-key`
- `cxbot-erpnext-api-secret`

Do not paste the values into chat, source files, shell arguments, or command history. Grant the runtime identity access to these secrets only:

```bash
for SECRET in cxbot-erpnext-api-key cxbot-erpnext-api-secret; do
  gcloud secrets add-iam-policy-binding "$SECRET" \
    --project="$PROJECT_ID" \
    --member="serviceAccount:$RUNTIME_SA" \
    --role="roles/secretmanager.secretAccessor"
done
```

The configured ERPNext company defaults to `Play Book Media`. The service reads `ERPNEXT_BASE_URL`, `ERPNEXT_COMPANY`, `ERPNEXT_API_KEY`, and `ERPNEXT_API_SECRET`. Keep the API key and secret in Secret Manager.

## 5. Configure the Cloud Run service for a later controlled test

The worker task dispatch deadline is 600 seconds. Cloud Run's current timeout is 60 seconds, so increase it before enabling Cloud Tasks. First deploy the integration code with the agent flag still disabled.

The non-secret task settings are:

- `CLOUD_TASKS_LOCATION`
- `CLOUD_TASKS_QUEUE`
- `TELEGRAM_TASK_TARGET_URL=$SERVICE_URL/internal/tasks/telegram`
- `TELEGRAM_TASK_SERVICE_ACCOUNT_EMAIL=$TASK_INVOKER_EMAIL`
- `TELEGRAM_TASK_OIDC_AUDIENCE=$SERVICE_URL`

Attach ERPNext credentials from Secret Manager as `ERPNEXT_API_KEY` and `ERPNEXT_API_SECRET`. Set `ERPNEXT_BASE_URL` and `ERPNEXT_COMPANY` as non-secret configuration. Do not enable `TELEGRAM_AGENT_ENABLED` as part of the initial code deployment.

Once the queue, IAM, Vertex AI access, ERPNext secret bindings, and a controlled synthetic Telegram test are ready, enable the staging agent explicitly. The application refuses to start the Telegram agent in production; this guide is staging-only.

## 6. Verify the worker before sending a test message

```bash
gcloud tasks queues describe "$QUEUE_NAME" --location="$TASKS_LOCATION" --project="$PROJECT_ID"
gcloud run services describe "$SERVICE_NAME" --region="$RUN_REGION" --project="$PROJECT_ID"
```

For the controlled staging test, verify:

1. The authenticated Telegram webhook stores the update and returns HTTP 202 with `status=queued`.
2. A deterministic task appears in Cloud Tasks.
3. Cloud Tasks invokes `/internal/tasks/telegram` with the expected OIDC identity.
4. The worker loads the persisted private-chat update and claims it exactly once.
5. Vertex AI returns a structured qualification response.
6. An unqualified conversation asks for missing details and creates no Lead.
7. A fully qualified synthetic conversation creates one ERPNext Lead with the conversation UUID in `custom_cxbot_conversation_id`.
8. Re-delivery does not create a second Lead.
9. The Telegram reply and processing result are persisted.

The current worker and database do not provide a transactional outbox for Telegram replies. If Telegram accepts a reply but the subsequent database commit fails, a retry may send a duplicate reply. Keep this staging-only and test with a controlled account; complete outbound delivery reconciliation before production use.

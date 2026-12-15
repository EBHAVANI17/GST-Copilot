#!/usr/bin/env bash
# Deploy GST Copilot to Google Cloud Run, with the database on Neon.
# Run it in Google Cloud Shell (shell.cloud.google.com) from the repository folder:
#   git clone https://github.com/EBHAVANI17/GST-Copilot && cd GST-Copilot
#   gcloud config set project YOUR_PROJECT_ID
#   ./scripts/deploy-cloudrun.sh
# Running it again builds and deploys the current code; secrets and schedules are kept.
# Guide: docs/deploy/cloud-run.md
set -euo pipefail

PROJECT=$(gcloud config get-value project 2>/dev/null)
REGION=${REGION:-asia-south1} # Mumbai
SERVICE=${SERVICE:-gst-copilot}
REPO=${REPO:-gst-copilot}
TZ_NAME=${TZ_NAME:-Asia/Kolkata}
[ -n "$PROJECT" ] || { echo "Set a project first: gcloud config set project YOUR_PROJECT_ID"; exit 1; }
IMAGE="$REGION-docker.pkg.dev/$PROJECT/$REPO/app:$(date +%Y%m%d-%H%M%S)"
echo "Project $PROJECT, region $REGION, service $SERVICE"

echo "== Turning on the Google services this needs"
gcloud services enable run.googleapis.com cloudbuild.googleapis.com \
  artifactregistry.googleapis.com secretmanager.googleapis.com cloudscheduler.googleapis.com

if ! gcloud artifacts repositories describe "$REPO" --location "$REGION" >/dev/null 2>&1; then
  gcloud artifacts repositories create "$REPO" --repository-format=docker --location "$REGION"
fi

secret() { # name, value: create the secret once; later runs keep it
  if ! gcloud secrets describe "$1" >/dev/null 2>&1; then
    printf '%s' "$2" | gcloud secrets create "$1" --data-file=- --replication-policy=automatic
  fi
}
if ! gcloud secrets describe database-url >/dev/null 2>&1; then
  read -r -s -p "Paste the Neon connection string (postgresql://...): " DB_URL; echo
  [ -n "$DB_URL" ] || { echo "A database connection string is required."; exit 1; }
  secret database-url "$DB_URL"
fi
secret secret-key "$(openssl rand -base64 48 | tr -d '\n')"
secret jobs-token "$(openssl rand -hex 32)"

RUNTIME_SA="$(gcloud projects describe "$PROJECT" --format='value(projectNumber)')-compute@developer.gserviceaccount.com"
for s in database-url secret-key jobs-token; do
  gcloud secrets add-iam-policy-binding "$s" --member "serviceAccount:$RUNTIME_SA" \
    --role roles/secretmanager.secretAccessor >/dev/null
done

echo "== Building the image (models included; about 10 minutes the first time)"
gcloud builds submit --config cloudbuild.yaml --substitutions=_IMAGE="$IMAGE" .

SECRETS="DATABASE_URL=database-url:latest,SECRET_KEY=secret-key:latest,JOBS_TOKEN=jobs-token:latest"

echo "== Applying database migrations"
gcloud run jobs deploy "$SERVICE-migrate" --image "$IMAGE" --region "$REGION" \
  --command alembic --args upgrade,head --set-secrets "$SECRETS" \
  --set-env-vars APP_ENV=production --max-retries 0 --task-timeout 600
gcloud run jobs execute "$SERVICE-migrate" --region "$REGION" --wait

echo "== Deploying the web service"
# Neither Redis nor a background worker: rate limits count in memory and Cloud Scheduler
# runs the daily jobs. Sign-ins are limited per proxy address (forwarded headers are not
# trusted); per-account lockout still stops password guessing.
ENV_VARS="APP_ENV=production,REDIS_URL=,WARMUP_ENABLED=false,RERANKER=cross-encoder"
ENV_VARS="$ENV_VARS,DB_POOL_SIZE=3,DB_MAX_OVERFLOW=2,RATE_LIMIT_AUTH_PER_MINUTE=60"
ENV_VARS="$ENV_VARS,AUTH_REQUIRED=true"
gcloud run deploy "$SERVICE" --image "$IMAGE" --region "$REGION" --allow-unauthenticated \
  --memory 1Gi --cpu 1 --min-instances 0 --max-instances 2 --concurrency 40 --timeout 300 \
  --set-secrets "$SECRETS" --update-env-vars "$ENV_VARS"
URL=$(gcloud run services describe "$SERVICE" --region "$REGION" --format 'value(status.url)')
gcloud run services update "$SERVICE" --region "$REGION" --update-env-vars "APP_BASE_URL=$URL" >/dev/null

echo "== Scheduling the daily jobs ($TZ_NAME)"
TOKEN=$(gcloud secrets versions access latest --secret jobs-token)
schedule() { # name, cron, path: create the job, or update it on later runs
  local common=(--location "$REGION" --schedule "$2" --time-zone "$TZ_NAME"
    --uri "$URL$3" --http-method POST --attempt-deadline 300s)
  if gcloud scheduler jobs describe "$1" --location "$REGION" >/dev/null 2>&1; then
    gcloud scheduler jobs update http "$1" "${common[@]}" \
      --update-headers "Authorization=Bearer $TOKEN" >/dev/null
  else
    gcloud scheduler jobs create http "$1" "${common[@]}" \
      --headers "Authorization=Bearer $TOKEN" >/dev/null
  fi
}
schedule gst-due-reminders "1 9 * * *" /internal/jobs/due-reminders     # 09:01 IST
schedule gst-retention-purge "17 3 * * *" /internal/jobs/retention-purge # 03:17 IST

echo
echo "Done. Open $URL and sign up: that creates your firm."
echo "Then stop strangers creating firms:"
echo "  gcloud run services update $SERVICE --region $REGION --update-env-vars ALLOW_SIGNUP=false"

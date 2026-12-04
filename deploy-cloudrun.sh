#!/usr/bin/env bash
# Deploy the API + landing page to Google Cloud Run (scales to zero).
# 2 vCPU / 4 GiB: OCR runs on the CPU inside the request (/v2/extract); 900 s covers a long scanned bill.
# Usage: ./deploy-cloudrun.sh            (uses the active gcloud project; reads keys from .env)
set -euo pipefail
cd "$(dirname "$0")"

PROJECT="${PROJECT:-$(gcloud config get-value project 2>/dev/null)}"
REGION="${REGION:-asia-south1}"
SERVICE="${SERVICE:-bill-extractor}"
PROJECT_NUMBER="$(gcloud projects describe "$PROJECT" --format='value(projectNumber)')"
RUN_SA="${PROJECT_NUMBER}-compute@developer.gserviceaccount.com"
PY="${PY:-.venv/bin/python}"

# Read a value from .env without printing it.
env_value() { "$PY" -c "import sys;from dotenv import dotenv_values;v=(dotenv_values('.env').get(sys.argv[1]) or '').strip();assert v, sys.argv[1]+' missing in .env';sys.stdout.write(v)" "$1"; }

# Create or update a secret, and let the Cloud Run service account read only that secret.
put_secret() {
  local name="$1" key="$2"
  if gcloud secrets describe "$name" --project "$PROJECT" >/dev/null 2>&1; then
    env_value "$key" | gcloud secrets versions add "$name" --project "$PROJECT" --data-file=- >/dev/null
  else
    env_value "$key" | gcloud secrets create "$name" --project "$PROJECT" --replication-policy=automatic --data-file=- >/dev/null
  fi
  gcloud secrets add-iam-policy-binding "$name" --project "$PROJECT" \
    --member="serviceAccount:${RUN_SA}" --role=roles/secretmanager.secretAccessor --format=none
}

put_secret bill-extractor-google-api-key GOOGLE_API_KEY
put_secret bill-extractor-langsmith-api-key LANGSMITH_API_KEY

# Never set LANGSMITH_PROJECT alongside the agent variables: the SDK then traces nothing.
gcloud run deploy "$SERVICE" \
  --project "$PROJECT" --region "$REGION" --source . \
  --allow-unauthenticated \
  --memory 4Gi --cpu 2 --cpu-boost --timeout 900 \
  --min-instances 0 --max-instances 2 \
  --set-secrets GOOGLE_API_KEY=bill-extractor-google-api-key:latest,LANGSMITH_API_KEY=bill-extractor-langsmith-api-key:latest \
  --set-env-vars LANGSMITH_TRACING=true,LANGSMITH_ENDPOINT=https://api.smith.langchain.com,LANGSMITH_AGENT_ID=medical-bill-extractor,LANGSMITH_AGENT_ENVIRONMENT=production,LANGSMITH_INCLUDE_IMAGES=false,APP_ENV=cloudrun

gcloud run services describe "$SERVICE" --project "$PROJECT" --region "$REGION" --format='value(status.url)'

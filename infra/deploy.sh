#!/usr/bin/env bash
# Stage only runtime dependencies, then deploy Extract as a Gen2 Pub/Sub function.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BUILD_DIR="$ROOT/build/function"
STAGE_ONLY="${STAGE_ONLY:-0}"
PROJECT="${GCP_PROJECT:-}"

if [[ "$STAGE_ONLY" != "1" && -z "$PROJECT" ]]; then
  command -v gcloud >/dev/null 2>&1 || { echo "ERROR: gcloud missing" >&2; exit 1; }
  PROJECT="$(gcloud config get-value project 2>/dev/null)"
fi
PROJECT="${PROJECT:-stage-only}"
REGION="${GCP_REGION:-asia-southeast2}"
TOPIC="${PUBSUB_TOPIC:-events}"
FUNCTION_NAME="${FUNCTION_NAME:-stream-extract}"
SA="${EXTRACT_SERVICE_ACCOUNT:-stream-extract@$PROJECT.iam.gserviceaccount.com}"

# BUILD_DIR is fixed under the repo's ignored build/ directory; never parameterize rm.
rm -rf "$BUILD_DIR"
mkdir -p "$BUILD_DIR"
cp -R "$ROOT/common" "$ROOT/extract" "$BUILD_DIR/"
cp "$ROOT/requirements-runtime.txt" "$BUILD_DIR/requirements.txt"
cp "$ROOT/infra/main.py" "$BUILD_DIR/main.py"
cp "$ROOT/.gcloudignore" "$BUILD_DIR/.gcloudignore"

if [[ "$STAGE_ONLY" == "1" ]]; then
  echo "Staged runtime source at $BUILD_DIR"
  exit 0
fi

if [[ -z "$PROJECT" || "$PROJECT" == "(unset)" ]]; then
  echo "ERROR: set GCP_PROJECT terlebih dahulu." >&2
  exit 1
fi

gcloud functions deploy "$FUNCTION_NAME" \
  --project="$PROJECT" \
  --gen2 \
  --runtime=python312 \
  --region="$REGION" \
  --source="$BUILD_DIR" \
  --entry-point=handle \
  --trigger-topic="$TOPIC" \
  --service-account="$SA" \
  --max-instances=20 \
  --memory=256MB \
  --timeout=540s \
  --retry \
  --set-env-vars="GCP_PROJECT=$PROJECT,GCP_REGION=$REGION"

echo "Deployed $FUNCTION_NAME. Topic: $TOPIC; max instances: 20; memory: 256 MB."

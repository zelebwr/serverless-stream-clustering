#!/usr/bin/env bash
# Setup idempotent untuk project yang SUDAH dibuat dan dihubungkan ke billing.
# Jalankan dari root repo: GCP_PROJECT=... BILLING_ACCOUNT=... bash infra/setup_gcp.sh
set -euo pipefail

REGION="${GCP_REGION:-asia-southeast2}"
TOPIC="${PUBSUB_TOPIC:-events}"
FUNCTION_SA_NAME="${FUNCTION_SA_NAME:-stream-extract}"
BUDGET_NAME="${BUDGET_NAME:-stream-clustering-5-usd}"

if ! command -v gcloud >/dev/null 2>&1; then
  echo "ERROR: gcloud belum terpasang." >&2
  exit 1
fi
PROJECT="${GCP_PROJECT:-$(gcloud config get-value project 2>/dev/null)}"
if [[ -z "$PROJECT" || "$PROJECT" == "(unset)" ]]; then
  echo "ERROR: set GCP_PROJECT atau gcloud config set project PROJECT_ID." >&2
  exit 1
fi
if [[ -z "$(gcloud auth list --filter=status:ACTIVE --format='value(account)')" ]]; then
  echo "ERROR: belum login. Jalankan gcloud auth login terlebih dahulu." >&2
  exit 1
fi

echo "==> Project: $PROJECT | region: $REGION"
gcloud projects describe "$PROJECT" >/dev/null

# Cloud Build + Artifact Registry dibutuhkan saat membangun function Gen2, meskipun
# tidak disebut sebagai layanan utama pada arsitektur.
APIS=(
  pubsub.googleapis.com
  cloudfunctions.googleapis.com
  run.googleapis.com
  cloudbuild.googleapis.com
  artifactregistry.googleapis.com
  eventarc.googleapis.com
  firestore.googleapis.com
  monitoring.googleapis.com
  logging.googleapis.com
  billingbudgets.googleapis.com
)
gcloud services enable "${APIS[@]}" --project="$PROJECT"

if ! gcloud pubsub topics describe "$TOPIC" --project="$PROJECT" >/dev/null 2>&1; then
  gcloud pubsub topics create "$TOPIC" --project="$PROJECT"
fi

# Lokasi/mode Firestore default tidak dapat diubah seenaknya setelah dibuat. Script
# tidak menimpa database yang ada; database Datastore-mode harus ditangani manual.
DB_TYPE="$(gcloud firestore databases describe --database='(default)' \
  --project="$PROJECT" --format='value(type)' 2>/dev/null || true)"
if [[ -z "$DB_TYPE" ]]; then
  gcloud firestore databases create --database='(default)' --location="$REGION" \
    --type=firestore-native --project="$PROJECT" --quiet
elif [[ "$DB_TYPE" != "FIRESTORE_NATIVE" ]]; then
  echo "ERROR: default database bertipe $DB_TYPE, bukan FIRESTORE_NATIVE." >&2
  exit 1
fi

FUNCTION_SA="$FUNCTION_SA_NAME@$PROJECT.iam.gserviceaccount.com"
if ! gcloud iam service-accounts describe "$FUNCTION_SA" --project="$PROJECT" >/dev/null 2>&1; then
  gcloud iam service-accounts create "$FUNCTION_SA_NAME" \
    --display-name='Serverless stream Extract runtime' --project="$PROJECT"
fi

# Runtime hanya mendapat role yang diperlukan, bukan Editor.
for role in \
  roles/datastore.user \
  roles/eventarc.eventReceiver \
  roles/run.invoker \
  roles/logging.logWriter \
  roles/monitoring.metricWriter; do
  gcloud projects add-iam-policy-binding "$PROJECT" \
    --member="serviceAccount:$FUNCTION_SA" --role="$role" >/dev/null
done

PROJECT_NUMBER="$(gcloud projects describe "$PROJECT" --format='value(projectNumber)')"
PUBSUB_AGENT="service-$PROJECT_NUMBER@gcp-sa-pubsub.iam.gserviceaccount.com"
gcloud projects add-iam-policy-binding "$PROJECT" \
  --member="serviceAccount:$PUBSUB_AGENT" \
  --role=roles/iam.serviceAccountTokenCreator >/dev/null

# Editor diminta oleh MASTER_PLAN. Email tidak disimpan di repo.
if [[ -n "${ASYA_EMAIL:-}" ]]; then
  gcloud projects add-iam-policy-binding "$PROJECT" \
    --member="user:$ASYA_EMAIL" --role=roles/editor >/dev/null
else
  echo "REMINDER: invite Asya sebagai Editor (set ASYA_EMAIL lalu rerun bila ingin via CLI)."
fi

# Budget alert BUKAN spending cap: layanan tidak berhenti otomatis saat $5 tercapai.
# Pembuatan lewat CLI bersifat opsional; beberapa billing account menolak nilai
# mata uang/filter tertentu. Kalau gagal, tetap lanjut dan buat alert manual di Console.
if [[ -n "${BILLING_ACCOUNT:-}" ]]; then
  EXISTING_BUDGET="$(gcloud billing budgets list --billing-account="$BILLING_ACCOUNT" \
    --filter="display_name=$BUDGET_NAME" --format='value(name)' 2>/dev/null || true)"
  if [[ -z "$EXISTING_BUDGET" ]]; then
    if ! gcloud billing budgets create --billing-account="$BILLING_ACCOUNT" \
      --display-name="$BUDGET_NAME" --budget-amount=5USD \
      --filter-projects="projects/$PROJECT" \
      --threshold-rule=percent=0.5 --threshold-rule=percent=0.9 \
      --threshold-rule=percent=1.0; then
      echo "WARNING: CLI gagal membuat budget (INVALID_ARGUMENT). Lanjutkan, lalu buat manual:"
      echo "  Billing > Budgets & alerts > Create budget > scope $PROJECT > amount 5 > alerts 50/90/100%"
    fi
  fi
  # A budget is only an alert, not a cap: prove it exists before any billable run.
  VERIFIED_BUDGET="$(gcloud billing budgets list --billing-account="$BILLING_ACCOUNT" \
    --filter="display_name=$BUDGET_NAME" --format='value(name)' 2>/dev/null || true)"
  if [[ -z "$VERIFIED_BUDGET" ]]; then
    echo "WARNING: budget '$BUDGET_NAME' belum terverifikasi lewat CLI. Lanjutkan, lalu buat/cek manual:"
    echo "  Billing > Budgets & alerts > Create budget > scope $PROJECT > amount 5 > alerts 50/90/100%"
  fi
else
  echo "WARNING: BILLING_ACCOUNT kosong; buat budget alert \$5 manual di Console sekarang."
fi

cat <<EOF

Setup selesai. Simpan nilai berikut di environment shell (bukan file kredensial):
  export GCP_PROJECT="$PROJECT"
  export GCP_REGION="$REGION"
  export PUBSUB_TOPIC="$TOPIC"
  export EXTRACT_SERVICE_ACCOUNT="$FUNCTION_SA"

Verifikasi budget alert \$5 dan akses Asya di Console sebelum checkpoint.
EOF

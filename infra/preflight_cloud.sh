#!/usr/bin/env bash
# Read-only Phase 7 preflight. Makes NO cloud writes, publishes nothing, deletes nothing.
# Usage:
#   export GCP_PROJECT='avid-atlas-476411-e3' GCP_REGION='asia-southeast2'
#   export BILLING_ACCOUNT='billingAccounts/019448-8B50F8-97609E'
#   bash infra/preflight_cloud.sh
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT" || exit 1

PROJECT="${GCP_PROJECT:-avid-atlas-476411-e3}"
REGION="${GCP_REGION:-asia-southeast2}"
TOPIC="${PUBSUB_TOPIC:-events}"
FUNCTION_NAME="${FUNCTION_NAME:-stream-extract}"
BILLING_ACCOUNT="${BILLING_ACCOUNT:-}"
BUDGET_NAME="${BUDGET_NAME:-stream-clustering-5-usd}"
FAIL=0

ok()   { printf 'OK    %s\n' "$*"; }
warn() { printf 'WARN  %s\n' "$*"; }
bad()  { printf 'FAIL  %s\n' "$*"; FAIL=1; }

echo "== local prerequisites =="
for f in protect/hasher.py protect/verify.py detect/export_microclusters.py \
         detect/offline_dbscan.py report/metrics.py report/cost.py \
         output/frozen-config.json data/BGL_2k.log data/Thunderbird_2k.log; do
  [[ -f "$f" ]] && ok "present $f" || bad "missing $f"
done

if [[ -x .venv/bin/python ]]; then
  if .venv/bin/python -c 'import google.cloud.firestore, google.cloud.pubsub_v1, sklearn, streamlit' 2>/dev/null; then
    ok "venv has google-cloud-firestore/pubsub, sklearn, streamlit"
  else
    bad "venv missing deps; run: uv pip install --python .venv/bin/python -r requirements.txt"
  fi
else
  bad ".venv/bin/python missing; run: uv venv --python 3.12 --clear .venv && uv pip install --python .venv/bin/python -r requirements.txt"
fi

for var in PUBSUB_EMULATOR_HOST FIRESTORE_EMULATOR_HOST; do
  if [[ -n "${!var:-}" ]]; then
    bad "$var is set (${!var}); run: unset PUBSUB_EMULATOR_HOST FIRESTORE_EMULATOR_HOST"
  else
    ok "$var unset"
  fi
done

if command -v sha256sum >/dev/null 2>&1; then
  if echo '2a819ea540909db682005c9cf948387a40729b5c2e9f19d430e29ce704825496  data/BGL_2k.log' | sha256sum -c - >/dev/null 2>&1 \
     && echo '903bbfa61c34d4803e4adcb0d726ff2eeb9a2e11971243269a2035fa6c3bbeb0  data/Thunderbird_2k.log' | sha256sum -c - >/dev/null 2>&1; then
    ok "evidence hashes match"
  else
    bad "evidence hash mismatch; do not run until data/ is restored"
  fi
fi

echo "== gcloud =="
if ! command -v gcloud >/dev/null 2>&1; then
  bad "gcloud not installed (install Google Cloud SDK, then: gcloud auth login && gcloud auth application-default login)"
  echo "Summary: $([[ $FAIL -eq 0 ]] && echo READY || echo NOT-READY) (cloud checks skipped: no gcloud)"
  exit "$FAIL"
fi
ok "gcloud present: $(gcloud version 2>/dev/null | head -1)"

ACTIVE_ACCOUNT="$(gcloud auth list --filter=status:ACTIVE --format='value(account)' 2>/dev/null | head -1)"
[[ -n "$ACTIVE_ACCOUNT" ]] && ok "active account: $ACTIVE_ACCOUNT" || bad "no active gcloud account; run: gcloud auth login"

if gcloud auth application-default print-access-token >/dev/null 2>&1; then
  ok "application-default credentials present (needed by Python scripts)"
else
  bad "no ADC; run: gcloud auth application-default login"
fi

echo "== project resources (read-only) =="
STATE="$(gcloud functions describe "$FUNCTION_NAME" --gen2 --project="$PROJECT" --region="$REGION" \
  --format='value(state)' 2>/dev/null || true)"
[[ "$STATE" == "ACTIVE" ]] && ok "function $FUNCTION_NAME state=ACTIVE" || bad "function $FUNCTION_NAME state='${STATE:-unknown}' (expect ACTIVE)"

TOPIC_FULL="$(gcloud pubsub topics describe "$TOPIC" --project="$PROJECT" --format='value(name)' 2>/dev/null || true)"
[[ -n "$TOPIC_FULL" ]] && ok "topic $TOPIC_FULL" || bad "topic $TOPIC missing (run infra/setup_gcp.sh with approval)"

DB_TYPE="$(gcloud firestore databases describe --database='(default)' --project="$PROJECT" \
  --format='value(type)' 2>/dev/null || true)"
[[ "$DB_TYPE" == "FIRESTORE_NATIVE" ]] && ok "firestore default database FIRESTORE_NATIVE" || bad "firestore type='${DB_TYPE:-unknown}' (expect FIRESTORE_NATIVE)"

if [[ -n "$BILLING_ACCOUNT" ]]; then
  BUDGET="$(gcloud billing budgets list --billing-account="$BILLING_ACCOUNT" \
    --filter="display_name=$BUDGET_NAME" --format='value(name)' 2>/dev/null || true)"
  [[ -n "$BUDGET" ]] && ok "budget $BUDGET_NAME present" || warn "budget $BUDGET_NAME not found via CLI; verify/create manually in Console (\$5, alerts 50/90/100%)"
else
  warn "BILLING_ACCOUNT unset; cannot verify budget (verify the \$5 alert manually in Console)"
fi

RUNTIME_SA="$(gcloud functions describe "$FUNCTION_NAME" --gen2 --project="$PROJECT" --region="$REGION" \
  --format='value(serviceConfig.serviceAccountEmail)' 2>/dev/null || true)"
[[ -n "$RUNTIME_SA" ]] && ok "runtime service account: $RUNTIME_SA" || warn "could not read runtime service account"

echo "== Firestore working collections (read-only counts; must be 0 before a run) =="
if [[ -x .venv/bin/python ]]; then
  .venv/bin/python - <<'PY' || bad "could not read Firestore counts (ADC missing or API error)"
from google.cloud import firestore
from common.config import GCP_PROJECT, FIRESTORE_DATABASE
client = firestore.Client(project=GCP_PROJECT, database=FIRESTORE_DATABASE)
for name in ("microclusters", "assignments", "instances"):
    print(f"      {name}: {sum(1 for _ in client.collection(name).stream())}")
PY
fi

echo
echo "Summary: $([[ $FAIL -eq 0 ]] && echo READY || echo NOT-READY)"
exit "$FAIL"

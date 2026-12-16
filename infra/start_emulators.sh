#!/usr/bin/env bash
# WAJIB di-source agar environment emulator sampai ke shell producer/Extract:
#   source infra/start_emulators.sh
# Stop dengan: bash infra/stop_emulators.sh
set -uo pipefail

if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then
  echo "Jalankan dengan: source infra/start_emulators.sh" >&2
  return 1 2>/dev/null || exit 1
fi
if ! command -v gcloud >/dev/null 2>&1; then
  echo "ERROR: gcloud belum terpasang." >&2
  return 1
fi

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
STATE_DIR="$ROOT/infra/.emulators"
mkdir -p "$STATE_DIR"
export GCP_PROJECT="${GCP_PROJECT:-local-stream-clustering}"
export PUBSUB_EMULATOR_HOST="127.0.0.1:8085"
export FIRESTORE_EMULATOR_HOST="127.0.0.1:8080"

start_if_needed() {
  local name="$1"
  shift
  local pid_file="$STATE_DIR/$name.pid"
  if [[ -f "$pid_file" ]] && kill -0 "$(cat "$pid_file")" 2>/dev/null; then
    echo "$name sudah berjalan (PID $(cat "$pid_file"))."
    return 0
  fi

  # Log tetap berada di folder yang di-ignore; evidence tidak disentuh.
  "$@" >"$STATE_DIR/$name.log" 2>&1 &
  local pid=$!
  echo "$pid" >"$pid_file"

  # Startup gagal harus terlihat sekarang, bukan saat producer mulai mengirim.
  local attempt
  for attempt in {1..30}; do
    if ! kill -0 "$pid" 2>/dev/null; then
      echo "ERROR: $name gagal start. Lihat $STATE_DIR/$name.log" >&2
      return 1
    fi
    if [[ "$name" == pubsub ]]; then
      (echo >/dev/tcp/127.0.0.1/8085) >/dev/null 2>&1 && return 0
    else
      (echo >/dev/tcp/127.0.0.1/8080) >/dev/null 2>&1 && return 0
    fi
    sleep 0.5
  done
  echo "ERROR: $name belum siap setelah 15 detik. Lihat $STATE_DIR/$name.log" >&2
  return 1
}

start_if_needed pubsub \
  gcloud beta emulators pubsub start --project="$GCP_PROJECT" \
  --host-port="$PUBSUB_EMULATOR_HOST" || return 1
start_if_needed firestore \
  gcloud emulators firestore start --host-port="$FIRESTORE_EMULATOR_HOST" || return 1

cat <<EOF
Emulator siap:
  GCP_PROJECT=$GCP_PROJECT
  PUBSUB_EMULATOR_HOST=$PUBSUB_EMULATOR_HOST
  FIRESTORE_EMULATOR_HOST=$FIRESTORE_EMULATOR_HOST

Topic emulator dibuat oleh collect.producer saat publisher pertama kali dibuat.
EOF

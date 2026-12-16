#!/usr/bin/env bash
# WAJIB di-source agar environment emulator sampai ke shell producer/Extract:
#   source infra/start_emulators.sh
# Stop dengan: bash infra/stop_emulators.sh
#
# PENTING: script ini TIDAK memakai `set -u`/`set -e`/`set -o pipefail`.
# Karena di-source ke shell interaktif, opsi itu akan bocor ke shell pemanggil dan
# membuat prompt (PROMPT_START, WEZTERM_HOSTNAME, ...) gagal dengan
# "unbound variable". Semua pengecekan di bawah memakai ekspansi yang aman.

if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then
  echo "Jalankan dengan: source infra/start_emulators.sh" >&2
  return 1 2>/dev/null || exit 1
fi
if ! command -v gcloud >/dev/null 2>&1; then
  echo "ERROR: gcloud belum terpasang." >&2
  return 1
fi

_em_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
_em_state="$_em_root/infra/.emulators"
mkdir -p "$_em_state"
export GCP_PROJECT="${GCP_PROJECT:-local-stream-clustering}"
export PUBSUB_EMULATOR_HOST="${PUBSUB_EMULATOR_HOST:-127.0.0.1:8085}"
export FIRESTORE_EMULATOR_HOST="${FIRESTORE_EMULATOR_HOST:-127.0.0.1:8080}"

port_open() { (echo >"/dev/tcp/127.0.0.1/$1") >/dev/null 2>&1; }

start_if_needed() {
  local name="$1" hostport="$2"
  shift 2
  local port="${hostport##*:}"
  local pid_file="$_em_state/$name.pid"

  if [[ -f "$pid_file" ]] && kill -0 "$(cat "$pid_file")" 2>/dev/null; then
    echo "$name sudah berjalan (PID $(cat "$pid_file"))."
    return 0
  fi

  # Port yang sudah dipakai proses lain akan membuat emulator langsung mati;
  # lebih baik dilaporkan sekarang daripada terlihat "siap" palsu.
  if port_open "$port"; then
    echo "ERROR: port $port sudah dipakai proses lain. Cek: ss -ltnp | grep ':$port'" >&2
    echo "       Hentikan proses itu (atau emulator lama: bash infra/stop_emulators.sh) lalu coba lagi." >&2
    return 1
  fi

  # Log tetap berada di folder yang di-ignore; evidence tidak disentuh.
  "$@" >"$_em_state/$name.log" 2>&1 &
  local pid=$!
  echo "$pid" >"$pid_file"

  local attempt
  for attempt in {1..30}; do
    if ! kill -0 "$pid" 2>/dev/null; then
      echo "ERROR: $name gagal start. Log terakhir ($_em_state/$name.log):" >&2
      tail -n 15 "$_em_state/$name.log" >&2
      rm -f "$pid_file"
      return 1
    fi
    if port_open "$port"; then
      return 0
    fi
    sleep 0.5
  done
  echo "ERROR: $name belum siap setelah 15 detik. Lihat $_em_state/$name.log" >&2
  return 1
}

if start_if_needed pubsub "$PUBSUB_EMULATOR_HOST" \
     gcloud beta emulators pubsub start --project="$GCP_PROJECT" \
     --host-port="$PUBSUB_EMULATOR_HOST" \
   && start_if_needed firestore "$FIRESTORE_EMULATOR_HOST" \
     gcloud emulators firestore start --host-port="$FIRESTORE_EMULATOR_HOST"; then
  cat <<EOF
Emulator siap:
  GCP_PROJECT=$GCP_PROJECT
  PUBSUB_EMULATOR_HOST=$PUBSUB_EMULATOR_HOST
  FIRESTORE_EMULATOR_HOST=$FIRESTORE_EMULATOR_HOST

Topic emulator dibuat oleh collect.producer saat publisher pertama kali dibuat.
EOF
  _em_rc=0
else
  _em_rc=1
fi

unset -f port_open start_if_needed 2>/dev/null
unset _em_root _em_state
( unset _em_rc 2>/dev/null; true )
if [[ "$_em_rc" -ne 0 ]]; then unset _em_rc; return 1; fi
unset _em_rc

#!/usr/bin/env bash
# Hentikan proses yang dicatat start_emulators.sh; jangan kill proses sembarangan.
set -uo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
STATE_DIR="$ROOT/infra/.emulators"

for name in pubsub firestore; do
  pid_file="$STATE_DIR/$name.pid"
  if [[ -f "$pid_file" ]]; then
    pid="$(cat "$pid_file")"
    if kill -0 "$pid" 2>/dev/null; then
      kill "$pid"
      echo "$name dihentikan (PID $pid)."
    else
      echo "$name sudah tidak berjalan (PID $pid)."
    fi
    rm -f "$pid_file"
  fi
done

# Wrapper `gcloud` bisa mati lebih dulu sedangkan proses Java emulator tetap hidup
# dan memegang port. Hanya target proses Java milik user ini yang command line-nya
# menyebut emulator Cloud (jangan sentuh proses lain).
for p in $(pgrep -u "$(id -u)" -f 'java' 2>/dev/null || true); do
  args="$(tr '\0' ' ' <"/proc/$p/cmdline" 2>/dev/null || true)"
  case "$args" in
    *cloud-pubsub-emulator*|*pubsub-emulator*|*cloud-firestore-emulator*|*firestore-emulator*)
      if kill "$p" 2>/dev/null; then
        echo "sisa proses emulator java dihentikan (PID $p)."
      fi
      ;;
  esac
done

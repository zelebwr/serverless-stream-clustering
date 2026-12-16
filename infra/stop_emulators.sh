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
    fi
    rm -f "$pid_file"
  fi
done

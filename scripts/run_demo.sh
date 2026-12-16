#!/usr/bin/env bash
# Satu run pipeline LENGKAP di cloud, dari log mentah sampai tabel hasil.
#
#   bash scripts/run_demo.sh <logfile> <rate> [start_line] [end_line]
#   contoh: bash scripts/run_demo.sh data/BGL_2k.log 50 1001 2000
#
# Urutan: reset Firestore -> producer (Collect+Protect) -> tunggu fungsi selesai (Extract)
#         -> export + DBSCAN (Detect) -> metrics + cost (Report) -> verify custody (Protect)
# Hasil tiap run disimpan terpisah di output/runs/<waktu>_<log>_r<rate>/ dan
# diringkas jadi satu baris di output/experiments.csv (bahan analisis cost & elasticity).
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
PY=.venv/bin/python
export PYTHONPATH="$ROOT"

LOG="${1:?pakai: run_demo.sh <logfile> <rate> [start_line] [end_line]}"
RATE="${2:?rate (event/detik) wajib}"
START="${3:-1}"
END="${4:-}"
[[ -f "$LOG" ]] || { echo "log tidak ditemukan: $LOG" >&2; exit 1; }

NAME="$(date +%Y%m%d-%H%M%S)_$(basename "$LOG" .log)_r${RATE}"
RUN_DIR="output/runs/$NAME"
mkdir -p "$RUN_DIR"
RANGE=(--start-line "$START"); [[ -n "$END" ]] && RANGE+=(--end-line "$END")

step() { printf '\n\033[1;32m== %s\033[0m\n' "$*"; }

step "0. Bersihkan output run sebelumnya (custody 1 file = 1 run)"
rm -f output/custody.jsonl output/metrics.json output/microclusters.json \
      output/assignments.json output/instances.json output/outliers.csv output/cost.json

step "1. Reset Firestore"
$PY scripts/firestore_tools.py reset

step "2. Producer: kirim $LOG (baris $START-${END:-akhir}) @ $RATE ev/s ke Pub/Sub"
T0=$($PY -c 'import time;print(time.time())')
$PY -m collect.producer "$LOG" --rate "$RATE" "${RANGE[@]}"
T1=$($PY -c 'import time;print(time.time())')
EVENTS=$($PY -c 'import json;print(json.load(open("output/metrics.json"))["events"])')

step "3. Tunggu fungsi serverless memproses $EVENTS event"
$PY scripts/firestore_tools.py wait --expected "$EVENTS" || echo "(lanjut walau belum lengkap)"
T2=$($PY -c 'import time;print(time.time())')

step "4. Detect: export micro-cluster + DBSCAN offline"
$PY -m detect.export_microclusters
$PY -m detect.offline_dbscan | tee "$RUN_DIR/detect.txt"

step "5. Report: metrics + cost"
$PY -m report.metrics
$PY -m report.cost

step "6. Protect: verifikasi chain of custody"
if $PY -m protect.verify output/custody.jsonl "$LOG" > "$RUN_DIR/verify.log" 2>&1; then
  echo OK > "$RUN_DIR/verify.txt"; else echo FAIL > "$RUN_DIR/verify.txt"; fi
cat "$RUN_DIR/verify.log"

step "7. Arsipkan hasil ke $RUN_DIR"
for f in custody.jsonl metrics.json microclusters.json assignments.json instances.json outliers.csv cost.json; do
  [[ -f "output/$f" ]] && cp "output/$f" "$RUN_DIR/"
done
PUB=$($PY -c "print($T1-$T0)"); DRAIN=$($PY -c "print($T2-$T0)")
$PY scripts/summarize_run.py "$RUN_DIR" --log "$(basename "$LOG")" --rate "$RATE" \
    --publish-s "$PUB" --drain-s "$DRAIN" --table output/experiments.csv
echo
echo "Selesai. Dashboard: .venv/bin/streamlit run report/dashboard.py"

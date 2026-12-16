#!/usr/bin/env python3
"""Baca log Loghub read-only, lalu stream Event ke Pub/Sub dengan rate tertentu.

Contoh:
  python collect/producer.py data/BGL_2k.log --rate 100 --dry-run
  python collect/producer.py data/BGL_2k.log --rate 100 --batch-size 100 \
      --start-line 1 --end-line 1000

Dry-run hanya mencetak JSON event ke stdout. Ia tidak menunggu rate, tidak mengirim
ke Pub/Sub, dan tidak menulis custody/metrics supaya data latihan tidak tercampur
dengan bukti run sungguhan.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import time
from collections.abc import Callable, Iterable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

# Mendukung perintah kontrak `python collect/producer.py` dari root repo. Tanpa ini,
# Python hanya memasukkan folder collect/ ke sys.path sehingga common/ tidak ditemukan.
ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from common.config import (DEFAULT_BATCH_SIZE, DEFAULT_RATE, GCP_PROJECT,
                           METRICS_JSON, PUBSUB_TOPIC)
from common.schema import Event

Publish = Callable[[Event], Any]
LogBatch = Callable[[list[dict], int, int], str]


# satu baris log -> Event (label, waktu UTC, isi)
def parse_line(line: str, line_no: int, event_id: int, source: str) -> Event:
    """Ubah `<label> <epoch_seconds> <raw>` menjadi Event sesuai kontrak."""
    parts = line.rstrip("\r\n").split(maxsplit=2)
    if len(parts) != 3:
        raise ValueError(f"baris {line_no}: expected <label> <epoch> <raw>")

    label, epoch_text, raw = parts
    try:
        epoch = int(epoch_text)
        ts_utc = datetime.fromtimestamp(epoch, tz=timezone.utc).strftime(
            "%Y-%m-%dT%H:%M:%SZ"
        )
    except (ValueError, OverflowError, OSError) as exc:
        raise ValueError(f"baris {line_no}: epoch tidak valid: {epoch_text!r}") from exc

    # Label diteruskan hanya untuk evaluasi Detect; Extract tidak memakainya sebagai fitur.
    return Event(event_id, ts_utc, source, line_no, raw, label)


# baca log read-only, ambil rentang baris yang diminta
def read_events(path: Path, start: int = 1, end: int | None = None) -> Iterable[Event]:
    """Yield event dari rentang nomor baris asli; event_id selalu mulai dari 0."""
    event_id = 0
    with path.open("r", encoding="utf-8", errors="replace") as evidence:  # read-only
        for line_no, line in enumerate(evidence, 1):
            if end is not None and line_no > end:
                break
            if line_no < start or not line.strip():
                continue
            yield parse_line(line, line_no, event_id, path.name)
            event_id += 1


# Penjaga kecepatan kirim: tepat N event per detik
class RateLimiter:
    """Pace rata-rata berbasis monotonic clock, bukan sleep tetap setelah publish.

    Target event ke-i adalah start + i/rate. Dengan demikian waktu publish tidak
    menumpuk menjadi delay tambahan. Jika publisher terlambat, kita tidak mengejar
    target dengan sleep negatif; Pub/Sub menyerap burst yang wajar.
    """

    def __init__(self, rate: int, clock=time.monotonic, sleeper=time.sleep):
        if rate <= 0:
            raise ValueError("rate harus > 0")
        self.rate = rate
        self.clock = clock
        self.sleeper = sleeper
        self.started = clock()
        self.index = 0

    # tidur secukupnya sampai giliran event berikutnya
    def wait(self) -> None:
        target = self.started + self.index / self.rate
        self.index += 1
        delay = target - self.clock()
        if delay > 0:
            self.sleeper(delay)


# tunggu Pub/Sub konfirmasi 1 batch, lalu hash batch itu (Protect)
def _finish_batch(
    batch: list[Event], futures: list[Any], log_batch: LogBatch | None
) -> int:
    """Ack seluruh publish sebelum batch dicatat sebagai custody."""
    for future in futures:
        if future is not None:  # dry-run tidak membuat Future Pub/Sub
            future.result()
    if log_batch is not None and batch:
        log_batch(
            [event.to_dict() for event in batch],
            batch[0].event_id,
            batch[-1].event_id,
        )
    return len(batch)


# INTI COLLECT: kirim event satu per satu ke Pub/Sub, per 100 event dicatat ke custody
def stream_events(
    events: Iterable[Event],
    publish: Publish,
    log_batch: LogBatch | None,
    rate: int = DEFAULT_RATE,
    batch_size: int = DEFAULT_BATCH_SIZE,
    pace: bool = True,
) -> int:
    """Publish event, acknowledge per batch, lalu panggil hook Protect milik Evan."""
    if batch_size <= 0:
        raise ValueError("batch_size harus > 0")
    limiter = RateLimiter(rate) if pace else None
    batch: list[Event] = []
    futures: list[Any] = []
    previous_id: int | None = None
    count = 0

    for event in events:
        if previous_id is not None and event.event_id != previous_id + 1:
            raise ValueError("event_id harus unik dan berurutan")
        if limiter is not None:
            limiter.wait()

        futures.append(publish(event))
        batch.append(event)
        previous_id = event.event_id

        if len(batch) == batch_size:
            count += _finish_batch(batch, futures, log_batch)
            batch, futures = [], []

    if batch:
        count += _finish_batch(batch, futures, log_batch)
    return count


# koneksi ke topic Pub/Sub 'events'
def make_pubsub_publisher() -> Publish:
    """Import Google hanya pada run nyata agar dry-run/test tetap ringan."""
    from google.cloud import pubsub_v1

    publisher = pubsub_v1.PublisherClient()
    topic_path = publisher.topic_path(GCP_PROJECT, PUBSUB_TOPIC)

    # Emulator tidak membuat topic otomatis; buat hanya saat variabel emulator ada.
    # Topic GCP tetap dibuat oleh infra/setup_gcp.sh supaya runtime tidak butuh admin.
    if os.environ.get("PUBSUB_EMULATOR_HOST"):
        from google.api_core.exceptions import AlreadyExists

        try:
            publisher.create_topic(request={"name": topic_path})
        except AlreadyExists:
            pass  # source infra/start_emulators.sh may be run repeatedly

    def publish(event: Event):
        # Jangan result() per event: itu membuat throughput menunggu latensi jaringan
        # satu per satu. Future di-ack bersama pada akhir setiap batch.
        return publisher.publish(topic_path, event.to_bytes())

    return publish


# sambungan ke fungsi hash milik modul Protect
def get_custody_hooks():
    """Ambil API Protect tanpa membuat ulang implementasi milik Evan."""
    try:
        from protect.hasher import log_batch, log_evidence
    except ModuleNotFoundError as exc:
        if exc.name != "protect.hasher":
            raise
        raise RuntimeError(
            "protect/hasher.py belum tersedia. Minta modul Protect Evan atau "
            "gunakan --dry-run untuk menguji Collect saja."
        ) from exc
    return log_evidence, log_batch


# tulis jumlah event, rate, durasi ke metrics.json
def update_metrics(
    events: int, rate: int, duration_s: float, path: Path = METRICS_JSON
) -> None:
    """Update hanya field milik Collect dan pertahankan field modul lain."""
    metrics: dict = {}
    if path.exists():
        with path.open("r", encoding="utf-8") as current:
            loaded = json.load(current)
        if not isinstance(loaded, dict):
            raise ValueError(f"{path} harus berisi JSON object")
        metrics = loaded

    metrics.update(
        events=int(events), rate=int(rate), duration_s=round(max(duration_s, 0.0), 3)
    )
    path.parent.mkdir(parents=True, exist_ok=True)

    # Atomic replace mencegah dashboard membaca JSON setengah tertulis.
    temp_name = None
    try:
        with tempfile.NamedTemporaryFile(
            "w", encoding="utf-8", dir=path.parent, prefix=".metrics-", delete=False
        ) as temp:
            temp_name = temp.name
            json.dump(metrics, temp, indent=2, sort_keys=True)
            temp.write("\n")
        os.replace(temp_name, path)
    finally:
        if temp_name is not None and os.path.exists(temp_name):
            os.unlink(temp_name)


# opsi CLI: --rate, --batch-size, --start-line, --end-line, --dry-run
def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("logfile", type=Path)
    parser.add_argument("--rate", type=int, default=DEFAULT_RATE, help="event/detik")
    parser.add_argument("--batch-size", type=int, default=DEFAULT_BATCH_SIZE)
    parser.add_argument("--start-line", type=int, default=1)
    parser.add_argument("--end-line", type=int)
    parser.add_argument(
        "--dry-run", action="store_true", help="cetak JSON; tanpa cloud/output/rate sleep"
    )
    return parser


# CLI: hash bukti -> kirim semua event -> hash bukti lagi
def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.rate <= 0 or args.batch_size <= 0:
        parser.error("--rate dan --batch-size harus > 0")
    if args.start_line < 1:
        parser.error("--start-line harus >= 1")
    if args.end_line is not None and args.end_line < args.start_line:
        parser.error("--end-line harus >= --start-line")
    if not args.logfile.is_file():
        parser.error(f"evidence tidak ditemukan: {args.logfile}")

    if args.dry_run:
        count = stream_events(
            read_events(args.logfile, args.start_line, args.end_line),
            lambda event: print(event.to_json()),
            log_batch=None,
            rate=args.rate,
            batch_size=args.batch_size,
            pace=False,
        )
        print(f"DRY-RUN: {count} event; tidak ada output yang ditulis", file=sys.stderr)
        return 0

    log_evidence, log_batch = get_custody_hooks()
    log_evidence(args.logfile)
    started = time.monotonic()
    try:
        count = stream_events(
            read_events(args.logfile, args.start_line, args.end_line),
            make_pubsub_publisher(),
            log_batch,
            rate=args.rate,
            batch_size=args.batch_size,
        )
    finally:
        # Hash ulang di akhir bahkan saat publish gagal: evidence harus tetap sama.
        log_evidence(args.logfile)
    duration_s = time.monotonic() - started

    update_metrics(count, args.rate, duration_s)
    print(f"Selesai: {count} event, {duration_s:.3f}s -> {METRICS_JSON}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

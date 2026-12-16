"""Append-only SHA-256 evidence/batch custody log with prev_hash links."""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

from common.config import CUSTODY_LOG

GENESIS_HASH = "0" * 64


# SHA-256 seluruh berkas bukti
def sha256_file(path: str | Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as evidence:
        for chunk in iter(lambda: evidence.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


# batch event -> bytes yang selalu sama (urutan key tetap), supaya hash konsisten
def canonical_batch(events: list[dict]) -> bytes:
    # Matches Event.to_json(): default separators, sorted keys, UTF-8, one line/event.
    return "".join(
        json.dumps(event, sort_keys=True, ensure_ascii=False) + "\n"
        for event in events
    ).encode("utf-8")


def record_hash(record: dict) -> str:
    """SHA-256 of the whole custody record (all fields except record_hash itself).

    Hashing only the batch content (``sha256``) would leave ts_utc, type, and the
    batch range unprotected: editing them would not break the chain. Covering the
    canonical JSON of the record makes every field tamper-evident.
    """
    payload = {key: value for key, value in record.items() if key != "record_hash"}
    canonical = json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


# ambil nomor & hash catatan terakhir (ujung rantai)
def _last_record() -> tuple[int, str]:
    if not CUSTODY_LOG.exists() or CUSTODY_LOG.stat().st_size == 0:
        return -1, GENESIS_HASH
    with CUSTODY_LOG.open("r", encoding="utf-8") as current:
        lines = [line for line in current if line.strip()]
    if not lines:
        return -1, GENESIS_HASH
    last = json.loads(lines[-1])
    if "record_hash" not in last:
        raise ValueError(
            "custody.jsonl berformat lama (tanpa record_hash); hapus file itu lalu ulangi run"
        )
    return int(last["seq"]), str(last["record_hash"])


# INTI PROTECT: tambah 1 catatan yang menunjuk hash catatan sebelumnya (hash chain)
def _append(record_type: str, content_hash: str,
            batch_start: int | None = None, batch_end: int | None = None) -> str:
    previous_seq, previous_hash = _last_record()
    record = {
        "seq": previous_seq + 1,
        "ts_utc": datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z"),
        "type": record_type,
        "batch_start": batch_start,
        "batch_end": batch_end,
        "sha256": content_hash,
        "prev_hash": previous_hash,
    }
    # prev_hash baris berikutnya menunjuk record_hash baris ini, sehingga perubahan
    # field apa pun (termasuk ts_utc/batch_start/batch_end) memutus rantai.
    record["record_hash"] = record_hash(record)
    CUSTODY_LOG.parent.mkdir(parents=True, exist_ok=True)
    # The producer is the single writer. One append keeps each JSONL record intact.
    with CUSTODY_LOG.open("a", encoding="utf-8") as custody:
        custody.write(json.dumps(record, sort_keys=True, ensure_ascii=False) + "\n")
        custody.flush()
    return content_hash


# catat hash berkas bukti (awal & akhir run)
def log_evidence(path: str | Path) -> str:
    return _append("evidence", sha256_file(path))


# catat hash 1 batch event yang sudah terkirim
def log_batch(events: list[dict], batch_start: int, batch_end: int) -> str:
    if not events:
        raise ValueError("batch tidak boleh kosong")
    ids = [int(event["event_id"]) for event in events]
    if ids != list(range(batch_start, batch_start + len(events))):
        raise ValueError("event_id batch harus berurutan dari batch_start")
    if batch_end != ids[-1]:
        raise ValueError("batch_end harus sama dengan event_id terakhir")
    return _append(
        "batch", hashlib.sha256(canonical_batch(events)).hexdigest(), batch_start, batch_end
    )

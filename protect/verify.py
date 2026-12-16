"""Verify one isolated producer run: python protect/verify.py CUSTODY EVIDENCE."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from protect.hasher import GENESIS_HASH, record_hash, sha256_file


# Error kalau rantai custody rusak (dicatat nomor catatannya)
class TamperError(ValueError):
    def __init__(self, seq: int, reason: str):
        self.seq = int(seq)
        self.reason = reason
        super().__init__(f"TAMPERED at seq {self.seq}: {reason}")


def _fail(seq: int, reason: str):
    raise TamperError(seq, reason)


# INTI VERIFY: hitung ulang semua hash, cek rantai & berkas bukti tidak berubah
def verify_chain(custody_path: str | Path, evidence_path: str | Path) -> None:
    try:
        lines = Path(custody_path).read_text(encoding="utf-8").splitlines()
    except OSError as exc:
        raise TamperError(0, str(exc)) from exc
    if len(lines) < 2:
        _fail(0, "custody harus berisi evidence awal dan akhir")

    records = []
    for index, line in enumerate(lines):
        try:
            records.append(json.loads(line))
        except json.JSONDecodeError as exc:
            _fail(index, f"JSON rusak: {exc}")

    for index, record in enumerate(records):
        seq = int(record.get("seq", index))
        if seq != index:
            _fail(seq, "seq tidak berurutan")
        required = {"ts_utc", "type", "sha256", "prev_hash", "batch_start", "batch_end", "record_hash"}
        if not required.issubset(record):
            _fail(seq, "field custody tidak lengkap")
        if record["record_hash"] != record_hash(record):
            _fail(seq, "record_hash tidak cocok (isi record diubah)")
        expected_prev = GENESIS_HASH if index == 0 else records[index - 1]["record_hash"]
        if record["prev_hash"] != expected_prev:
            _fail(seq, "prev_hash tidak cocok")
        if record["type"] not in {"evidence", "batch"}:
            _fail(seq, "type tidak dikenal")

    if records[0]["type"] != "evidence":
        _fail(0, "record pertama bukan evidence")
    if records[-1]["type"] != "evidence":
        _fail(records[-1]["seq"], "record terakhir bukan evidence")
    if any(r["type"] == "evidence" for r in records[1:-1]):
        _fail(next(r["seq"] for r in records[1:-1] if r["type"] == "evidence"),
              "lebih dari satu run berada dalam satu custody file")

    next_start = 0
    for record in records[1:-1]:
        start, end = record["batch_start"], record["batch_end"]
        if not isinstance(start, int) or not isinstance(end, int) or start != next_start or end < start:
            _fail(record["seq"], "rentang batch tidak berurutan")
        next_start = end + 1

    actual = sha256_file(evidence_path)
    if records[0]["sha256"] != actual:
        _fail(records[0]["seq"], "hash evidence awal tidak cocok")
    if records[-1]["sha256"] != actual:
        _fail(records[-1]["seq"], "hash evidence akhir tidak cocok")


# CLI: cetak OK atau FAIL
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("custody", type=Path)
    parser.add_argument("evidence", type=Path)
    args = parser.parse_args(argv)
    try:
        verify_chain(args.custody, args.evidence)
    except (TamperError, OSError, ValueError, KeyError) as exc:
        seq = exc.seq if isinstance(exc, TamperError) else 0
        print(f"TAMPERED at seq {seq}")
        return 1
    print("OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

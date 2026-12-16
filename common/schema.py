"""Kontrak data Event: format yang dikirim Collect -> Pub/Sub -> Extract.

Semua modul memakai class ini supaya nama field selalu sama.
Lihat MASTER_PLAN bagian 3.
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass

from common.config import NORMAL_LABEL

REQUIRED_FIELDS = ("event_id", "ts_utc", "source", "line_no", "raw", "label")


# Satu baris log yang dikirim lewat Pub/Sub (kontrak data semua modul)
@dataclass
class Event:
    event_id: int   # unik, berurutan mulai dari 0
    ts_utc: str     # ISO 8601 UTC, contoh "2005-06-03T15:42:50Z"
    source: str     # nama file evidence, contoh "BGL_2k.log"
    line_no: int    # nomor baris di file evidence (mulai dari 1), untuk bukti di report
    raw: str        # isi baris setelah label & epoch dibuang
    label: str      # "-" = normal; selain itu anomali. JANGAN dipakai sebagai fitur.

    # True kalau label bukan '-' (hanya untuk evaluasi, bukan deteksi)
    @property
    def is_anomaly(self) -> bool:
        return self.label != NORMAL_LABEL

    def to_dict(self) -> dict:
        return asdict(self)

    def to_json(self) -> str:
        # sort_keys supaya hasil JSON selalu sama -> hash SHA-256 konsisten (dipakai Protect)
        return json.dumps(self.to_dict(), sort_keys=True, ensure_ascii=False)

    def to_bytes(self) -> bytes:
        """Payload untuk dikirim ke Pub/Sub."""
        return self.to_json().encode("utf-8")

    # dict -> Event, error kalau ada field yang hilang
    @classmethod
    def from_dict(cls, d: dict) -> "Event":
        missing = [f for f in REQUIRED_FIELDS if f not in d]
        if missing:
            raise ValueError(f"Event tidak lengkap, field hilang: {missing}")
        return cls(
            event_id=int(d["event_id"]),
            ts_utc=str(d["ts_utc"]),
            source=str(d["source"]),
            line_no=int(d["line_no"]),
            raw=str(d["raw"]),
            label=str(d["label"]),
        )

    @classmethod
    def from_bytes(cls, data: bytes) -> "Event":
        """Dipakai Extract saat menerima pesan dari Pub/Sub."""
        return cls.from_dict(json.loads(data.decode("utf-8")))

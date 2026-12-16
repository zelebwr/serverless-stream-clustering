"""Fungsi serverless (Cloud Run functions) modul 3 EXTRACT.

Alur setiap kali Pub/Sub mengirim satu event:
  pesan Pub/Sub -> Event -> vektor fitur -> pilih micro-cluster -> simpan atomik ke Firestore

Entry point untuk deploy: handle   (lihat infra/deploy.sh)
"""
from __future__ import annotations

import base64
import json
import time
import uuid
from datetime import datetime

import functions_framework

from common.schema import Event
from extract.features import to_vector
from extract.microcluster import MicroCluster, choose_cluster

# Dibuat SEKALI saat instance baru menyala (cold start). Setiap instance punya ID
# berbeda, jadi jumlah ID unik di koleksi "instances" = jumlah instance yang pernah
# dipakai. Dari sini kita mengukur scaling.
INSTANCE_ID = uuid.uuid4().hex[:12]

_store = None  # dibuat saat event pertama, lalu dipakai ulang selama instance hidup


# koneksi Firestore, dibuat sekali per instance lalu dipakai ulang
def get_store():
    global _store
    if _store is None:
        from extract.store import FirestoreStore
        _store = FirestoreStore()
    return _store


# '2005-06-03T15:42:50Z' -> detik epoch
def utc_to_epoch(ts_utc: str) -> float:
    return datetime.fromisoformat(ts_utc.replace("Z", "+00:00")).timestamp()


def process_event(event: Event, store, instance_id: str = INSTANCE_ID) -> dict:
    """Logika inti, sengaja dipisah dari handle() supaya bisa dites tanpa Pub/Sub."""
    started = time.perf_counter()

    x = to_vector(event.raw)
    ts = utc_to_epoch(event.ts_utc)
    target, reason = choose_cluster(x, store.get_clusters())

    is_new = target is None
    if is_new:
        target = MicroCluster.new(f"mc_{uuid.uuid4().hex[:8]}", x, ts)

    exec_ms = (time.perf_counter() - started) * 1000
    saved = store.record(event, x, target, is_new, ts, instance_id, exec_ms)
    return {"event_id": event.event_id, "mc_id": target.mc_id,
            "reason": reason if saved else "duplicate", "instance": instance_id}


@functions_framework.cloud_event
def handle(cloud_event):
    """Dipanggil otomatis oleh Pub/Sub. Isi pesan ada di data.message.data (base64)."""
    try:
        payload = base64.b64decode(cloud_event.data["message"]["data"])
        event = Event.from_bytes(payload)
    except (KeyError, ValueError, TypeError) as err:
        # Pesan rusak TIDAK di-raise: kalau error, Pub/Sub akan mengulang terus.
        print(json.dumps({"severity": "WARNING", "message": f"pesan rusak dilewati: {err}"}))
        return

    # Error Firestore sengaja tidak ditangkap: biarkan gagal supaya Pub/Sub mengirim
    # ulang. Aman, karena record() idempoten (event duplikat diabaikan).
    result = process_event(event, get_store())
    print(json.dumps({"severity": "INFO", **result}))

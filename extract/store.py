"""Tempat menyimpan micro-cluster.

Dua versi dengan cara pakai yang sama:
- InMemoryStore  : semua di memori. Untuk tes lokal tanpa Google Cloud.
- FirestoreStore : Firestore sungguhan atau emulator. Dipakai fungsi serverless.

Fungsi serverless tidak boleh menyimpan state penting di memorinya sendiri,
karena instance bisa dimatikan kapan saja dan tiap instance punya memori terpisah.
Karena itu micro-cluster disimpan di Firestore yang dipakai bersama semua instance.
"""
from __future__ import annotations

import time

import numpy as np

from common.config import (CACHE_TTL_S, COL_ASSIGNMENTS, COL_INSTANCES,
                           COL_MICROCLUSTERS, D, FIRESTORE_DATABASE,
                           GCP_PROJECT)
from common.schema import Event
from extract.microcluster import MicroCluster


IDLE_REREGISTER_S = 30.0  # jeda antar-run selalu lebih lama dari ini


def assignment_doc(event: Event, mc_id: str) -> dict:
    """Catatan event -> micro-cluster. Dipakai Detect untuk memetakan outlier ke baris log asli."""
    return {
        "event_id": event.event_id, "mc_id": mc_id, "ts_utc": event.ts_utc,
        "source": event.source, "line_no": event.line_no,
        "raw": event.raw, "label": event.label,
    }


# Versi tes: simpan di memori, tanpa Google Cloud
class InMemoryStore:
    def __init__(self):
        self.clusters: dict[str, MicroCluster] = {}
        self.assignments: dict[int, dict] = {}

    def get_clusters(self) -> list[MicroCluster]:
        return list(self.clusters.values())

    # catat event; tolak kalau event_id sudah pernah ada
    def record(self, event: Event, x: np.ndarray, mc: MicroCluster, is_new: bool,
               ts: float, instance_id: str, exec_ms: float) -> bool:
        if event.event_id in self.assignments:
            return False  # event duplikat, abaikan
        if is_new:
            self.clusters[mc.mc_id] = mc
        else:
            mc.absorb(x, ts)
        self.assignments[event.event_id] = assignment_doc(event, mc.mc_id)
        return True


# Versi cloud: semua instance berbagi micro-cluster lewat Firestore
class FirestoreStore:
    def __init__(self, project: str = GCP_PROJECT, database: str = FIRESTORE_DATABASE):
        # Import di sini supaya InMemoryStore tetap bisa dipakai tanpa library Google
        from google.cloud import firestore
        self.fs = firestore
        self.db = firestore.Client(project=project, database=database)
        self._cache: dict[str, MicroCluster] = {}
        self._loaded_at = 0.0
        self._registered = False
        self._last_record = 0.0  # time.time() tulisan terakhir instance ini

    def get_clusters(self) -> list[MicroCluster]:
        """Daftar micro-cluster disimpan sementara (cache) di memori instance dan
        di-refresh dari Firestore tiap CACHE_TTL_S detik.

        Trade-off: tanpa cache, setiap event harus membaca ratusan dokumen
        (lambat dan mahal). Dengan cache, sebuah instance bisa belum melihat
        micro-cluster baru buatan instance lain selama <= 2 detik. Akibatnya kadang
        muncul dua micro-cluster yang mirip, tapi itu tidak masalah karena tahap
        offline (DBSCAN di modul Detect) akan menggabungkannya.
        """
        if time.time() - self._loaded_at > CACHE_TTL_S:
            docs = self.db.collection(COL_MICROCLUSTERS).stream()
            self._cache = {d.id: MicroCluster.from_firestore(d.id, d.to_dict()) for d in docs}
            self._loaded_at = time.time()
        return list(self._cache.values())

    # INTI PENYIMPANAN: 1 batch atomik = assignment + update CF + catatan instance
    def record(self, event: Event, x: np.ndarray, mc: MicroCluster, is_new: bool,
               ts: float, instance_id: str, exec_ms: float) -> bool:
        from google.api_core.exceptions import AlreadyExists

        fs = self.fs
        mc_ref = self.db.collection(COL_MICROCLUSTERS).document(mc.mc_id)
        as_ref = self.db.collection(COL_ASSIGNMENTS).document(str(event.event_id))
        in_ref = self.db.collection(COL_INSTANCES).document(instance_id)

        # Semua tulisan dalam satu BATCH: berhasil semua atau gagal semua.
        batch = self.db.batch()

        # 1. create() GAGAL kalau dokumen sudah ada. Pub/Sub bisa mengirim pesan yang
        #    sama lebih dari sekali (at-least-once delivery). Kalau event ini sudah
        #    pernah diproses, seluruh batch ditolak, jadi micro-cluster tidak
        #    terhitung dua kali (idempoten).
        batch.create(as_ref, assignment_doc(event, mc.mc_id))

        # 2. Update micro-cluster
        if is_new:
            batch.create(mc_ref, mc.to_firestore())
        else:
            # Increment = penjumlahan ATOMIK di server Firestore. Kalau 10 instance
            # menambah ke micro-cluster yang sama di waktu bersamaan, tidak ada
            # update yang hilang (race condition). Ini alasan pakai CF = (N, LS, SS).
            update = {"N": fs.Increment(1),
                      "first_ts": fs.Minimum(ts), "last_ts": fs.Maximum(ts)}
            for i in range(D):
                update[f"LS_{i}"] = fs.Increment(float(x[i]))
                update[f"SS_{i}"] = fs.Increment(float(x[i] * x[i]))
            batch.update(mc_ref, update)

        # 3. Catatan instance: untuk menghitung scaling (berapa instance aktif) dan biaya
        inst = {"last_seen": fs.SERVER_TIMESTAMP, "count": fs.Increment(1),
                "exec_ms_total": fs.Increment(exec_ms)}
        # Instance yang masih hangat bisa dipakai lagi oleh run berikutnya (setelah
        # Firestore di-reset). Kalau sudah lama menganggur, anggap run baru dan tulis
        # ulang first_seen, supaya jendela aktif instance di run baru tetap lengkap.
        if time.time() - self._last_record > IDLE_REREGISTER_S:
            self._registered = False
        if not self._registered:
            inst["first_seen"] = fs.SERVER_TIMESTAMP
        batch.set(in_ref, inst, merge=True)

        try:
            batch.commit()
        except AlreadyExists:
            return False  # event duplikat dari Pub/Sub, aman diabaikan
        self._registered = True
        self._last_record = time.time()

        # Samakan cache lokal supaya event berikutnya di instance ini langsung melihat perubahan
        if is_new:
            self._cache[mc.mc_id] = mc
        else:
            mc.absorb(x, ts)
        return True

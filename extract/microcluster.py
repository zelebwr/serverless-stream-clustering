"""Micro-cluster dan algoritma clustering online (gaya CluStream).

Satu micro-cluster disimpan sebagai Cluster Feature CF = (N, LS, SS):
  N  = jumlah event di dalamnya
  LS = Linear Sum, jumlah semua vektor          (vektor D dimensi)
  SS = Squared Sum, jumlah kuadrat semua vektor (vektor D dimensi)

Kenapa CF? Karena event bisa ditambahkan cukup dengan PENJUMLAHAN:
  N += 1, LS += x, SS += x^2
Kita tidak perlu menyimpan semua event lama. Penjumlahan juga bisa dilakukan
secara atomik di Firestore (Increment), jadi aman walau banyak instance serverless
meng-update micro-cluster yang sama bersamaan.

Dari CF kita bisa menghitung:
  center = LS / N
  radius = sqrt( sum( SS/N - center^2 ) )   (rata-rata jarak event ke center)
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from common.config import D, MAX_MICROCLUSTERS, MIN_RADIUS, RADIUS_FACTOR


@dataclass
# Satu kelompok log mirip, diringkas jadi CF = (N, LS, SS)
class MicroCluster:
    mc_id: str
    N: int
    LS: np.ndarray
    SS: np.ndarray
    first_ts: float = 0.0  # epoch detik (UTC) event pertama
    last_ts: float = 0.0   # epoch detik (UTC) event terakhir
    extra: dict = field(default_factory=dict)

    @classmethod
    # micro-cluster baru berisi 1 event
    def new(cls, mc_id: str, x: np.ndarray, ts: float) -> "MicroCluster":
        return cls(mc_id, 1, x.copy(), x * x, ts, ts)

    # titik tengah = LS / N
    def center(self) -> np.ndarray:
        return self.LS / self.N

    # seberapa menyebar isinya, dihitung dari SS dan center
    def radius(self) -> float:
        c = self.center()
        variance = self.SS / self.N - c * c
        # max(..., 0): hasil pengurangan float kadang sedikit negatif (-1e-17)
        return float(np.sqrt(max(variance.sum(), 0.0)))

    # masukkan 1 event: N+1, LS+x, SS+x²
    def absorb(self, x: np.ndarray, ts: float) -> None:
        self.N += 1
        self.LS = self.LS + x
        self.SS = self.SS + x * x
        self.first_ts = min(self.first_ts, ts)
        self.last_ts = max(self.last_ts, ts)

    # --- konversi format penyimpanan ---------------------------------------
    def to_firestore(self) -> dict:
        """Firestore: LS dan SS disimpan per elemen (LS_0, LS_1, ...) supaya tiap
        elemen bisa di-Increment secara atomik."""
        doc = {"N": self.N, "first_ts": self.first_ts, "last_ts": self.last_ts}
        for i in range(D):
            doc[f"LS_{i}"] = float(self.LS[i])
            doc[f"SS_{i}"] = float(self.SS[i])
        return doc

    @classmethod
    # dokumen Firestore -> objek MicroCluster
    def from_firestore(cls, mc_id: str, doc: dict) -> "MicroCluster":
        LS = np.array([doc.get(f"LS_{i}", 0.0) for i in range(D)])
        SS = np.array([doc.get(f"SS_{i}", 0.0) for i in range(D)])
        return cls(mc_id, int(doc["N"]), LS, SS,
                   float(doc.get("first_ts", 0.0)), float(doc.get("last_ts", 0.0)))

    def to_json(self) -> dict:
        """Format output/microclusters.json (input modul Detect)."""
        return {
            "mc_id": self.mc_id, "N": self.N,
            "LS": self.LS.tolist(), "SS": self.SS.tolist(),
            "center": self.center().tolist(), "radius": self.radius(),
            "first_ts": self.first_ts, "last_ts": self.last_ts,
        }


def find_nearest(x: np.ndarray, clusters: list[MicroCluster]):
    """Kembalikan (micro-cluster terdekat, jarak Euclidean), atau (None, inf) jika kosong."""
    best, best_dist = None, float("inf")
    for mc in clusters:
        dist = float(np.linalg.norm(x - mc.center()))
        if dist < best_dist:
            best, best_dist = mc, dist
    return best, best_dist


def choose_cluster(x: np.ndarray, clusters: list[MicroCluster]):
    """Inti algoritma online. Kembalikan (micro-cluster tujuan atau None, alasan).

    None artinya event ini harus membuat micro-cluster BARU.
    - Event cukup dekat dengan micro-cluster terdekat (jarak <= batas) -> gabung.
    - Kalau tidak -> buat baru. Event aneh biasanya berakhir di micro-cluster
      kecil sendirian, dan itulah yang nanti dicari modul Detect.
    - Kalau jumlah micro-cluster sudah maksimum -> paksa gabung ke yang terdekat,
      supaya memori dan penyimpanan tidak tumbuh tanpa batas.
    """
    nearest, dist = find_nearest(x, clusters)
    if nearest is None:
        return None, "first"

    # Micro-cluster dengan N=1 radiusnya 0, jadi dipakai batas minimum MIN_RADIUS
    boundary = max(RADIUS_FACTOR * nearest.radius(), MIN_RADIUS)
    if dist <= boundary:
        return nearest, "absorb"
    if len(clusters) >= MAX_MICROCLUSTERS:
        return nearest, "forced"
    return None, "new"

"""Mengubah satu baris log (teks) menjadi vektor angka berdimensi D.

Clustering butuh angka, bukan teks. Vektor terdiri dari:
  [0 .. HASH_DIM-1]  hashing trick: frekuensi kata, dinormalisasi panjangnya jadi 1
  [SEVERITY_INDEX]   tingkat keparahan (FATAL=1, ERROR=0.7, WARN=0.4, lainnya 0) x SEVERITY_WEIGHT
  [LENGTH_INDEX]     panjang pesan (jumlah kata / 30, maksimal 1)
"""
import hashlib
import re

import numpy as np

from common.config import D, HASH_DIM, LENGTH_INDEX, SEVERITY_INDEX, SEVERITY_WEIGHT

# Kata kunci severity. Diambil nilai tertinggi yang muncul di baris.
SEVERITY_WORDS = {
    "fatal": 1.0, "panic": 1.0, "severe": 1.0, "critical": 1.0, "emerg": 1.0,
    "failure": 0.7, "failed": 0.7, "error": 0.7,
    "warning": 0.4, "warn": 0.4,
}

# Hanya ambil kata huruf (minimal 2 huruf). Angka, alamat IP, hex, ID node, dan
# timestamp otomatis terbuang, karena nilainya selalu berubah dan bukan "jenis" kejadian.
TOKEN_RE = re.compile(r"[a-z]{2,}")


# log -> daftar kata (huruf saja; angka, hex, ID node dibuang)
def tokenize(raw: str) -> list[str]:
    return TOKEN_RE.findall(raw.lower())


def token_bucket(token: str) -> int:
    """Memetakan kata ke salah satu dari HASH_DIM ember.

    Sengaja memakai MD5, BUKAN hash() bawaan Python: hash() bawaan diacak setiap
    proses dijalankan, padahal tiap instance serverless adalah proses berbeda.
    Kalau pakai hash(), kata yang sama bisa masuk ember berbeda di instance berbeda
    dan micro-cluster jadi kacau. MD5 selalu memberi hasil yang sama.
    """
    return int(hashlib.md5(token.encode("utf-8")).hexdigest(), 16) % HASH_DIM


# skor keparahan tertinggi di baris: FATAL=1, ERROR=0.7, WARN=0.4, lainnya 0
def severity(tokens: list[str]) -> float:
    return max((SEVERITY_WORDS.get(t, 0.0) for t in tokens), default=0.0)


# INTI FITUR: teks log -> 18 angka (16 hash kata + severity + panjang)
def to_vector(raw: str) -> np.ndarray:
    tokens = tokenize(raw)
    vec = np.zeros(D)

    for t in tokens:
        vec[token_bucket(t)] += 1
    norm = np.linalg.norm(vec[:HASH_DIM])
    if norm > 0:
        # Normalisasi: pesan panjang dan pendek dengan kata yang sama dianggap mirip
        vec[:HASH_DIM] /= norm

    vec[SEVERITY_INDEX] = SEVERITY_WEIGHT * severity(tokens)
    vec[LENGTH_INDEX] = min(len(tokens) / 30, 1.0)
    return vec

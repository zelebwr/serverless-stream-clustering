"""Oddstream LIVE: pantau pipeline serverless SAAT log masih mengalir.

  .venv/bin/streamlit run report/live_dashboard.py

Jalankan bersamaan dengan producer (scripts/run_demo.sh). Halaman refresh
sendiri tiap 2 detik dan HANYA membaca data kecil dari Firestore:
  - jumlah event diproses  -> aggregation count (tidak membaca semua dokumen)
  - koleksi instances      -> puluhan dokumen (siapa yang sedang menyala)
  - koleksi microclusters  -> ratusan dokumen ringkasan CF (bukan jutaan log)
  - 12 event terakhir      -> untuk aliran log
Detect di sini = aturan yang sama dengan detect/offline_dbscan.py, dijalankan
pada ringkasan micro-cluster terkini. Angka akurasi final tetap dari run_demo.sh.
"""
from __future__ import annotations

import html
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from common.config import (COL_ASSIGNMENTS, COL_INSTANCES, COL_MICROCLUSTERS,
                           FIRESTORE_DATABASE, GCP_PROJECT, SEVERITY_WEIGHT)
from detect.offline_dbscan import evaluate, outlier_reason_map
from extract.microcluster import MicroCluster
from report.cost import estimate_cost

REFRESH_S = 2
ACTIVE_WINDOW_S = 5      # instance dianggap aktif kalau memproses event <= 5 detik terakhir
MEMORY_MB = 256          # sama dengan infra/deploy.sh
LIME, WHITE, GREY, DIM = "#C6F432", "#FFFFFF", "#8E8E95", "#4A4A50"


# koneksi Firestore, dibuat sekali untuk seluruh sesi dashboard
@st.cache_resource
def firestore_client():
    from google.cloud import firestore
    return firestore.Client(project=GCP_PROJECT, database=FIRESTORE_DATABASE)


# ambil keadaan terkini: jumlah event, instance, micro-cluster, 12 log terbaru
def snapshot(db) -> dict:
    from google.cloud import firestore
    processed = int(db.collection(COL_ASSIGNMENTS).count().get()[0][0].value)
    instances = [d.to_dict() for d in db.collection(COL_INSTANCES).stream()]
    clusters = [MicroCluster.from_firestore(d.id, d.to_dict()).to_json()
                for d in db.collection(COL_MICROCLUSTERS).stream()]
    latest = [d.to_dict() for d in db.collection(COL_ASSIGNMENTS)
              .order_by("event_id", direction=firestore.Query.DESCENDING).limit(12).stream()]
    return {"t": time.time(), "processed": processed, "instances": instances,
            "clusters": clusters, "latest": latest}


def sync_labels(db, processed: int) -> list[dict]:
    """Salinan lokal (mc_id, label) semua event yang sudah diproses, untuk precision/recall.

    Label TIDAK dipakai untuk deteksi, hanya untuk evaluasi (sama dengan offline_dbscan).
    Supaya murah, tiap event cukup dibaca SEKALI: tiap refresh hanya membaca event dengan
    event_id di atas bagian yang sudah lengkap. Event bisa selesai tidak berurutan
    (banyak instance paralel), jadi celah kecil di atas titik lengkap dibaca ulang.
    """
    cache: dict = st.session_state.setdefault("labels", {})
    if processed < len(cache):
        cache.clear()  # Firestore di-reset: run baru
    if len(cache) < processed:
        done = st.session_state.get("labels_done", -1)
        while done + 1 in cache:
            done += 1
        query = (db.collection(COL_ASSIGNMENTS).where("event_id", ">", done)
                 .order_by("event_id").select(["event_id", "mc_id", "label"]).limit(20000))
        for doc in query.stream():
            row = doc.to_dict()
            cache[int(row["event_id"])] = {"mc_id": row["mc_id"], "label": row["label"]}
        while done + 1 in cache:
            done += 1
        st.session_state["labels_done"] = done
    return list(cache.values())


# instance dianggap aktif kalau menulis dalam 5 detik terakhir
def active_instances(instances: list[dict], now: datetime) -> int:
    return sum(1 for row in instances
               if row.get("last_seen") and (now - row["last_seen"]).total_seconds() <= ACTIVE_WINDOW_S)


# biaya berjalan dengan rumus yang sama seperti report/cost.py
def running_cost(processed: int, instances: list[dict]) -> dict:
    count = sum(int(r.get("count", 0)) for r in instances)
    exec_ms = sum(float(r.get("exec_ms_total", 0.0)) for r in instances)
    return estimate_cost({
        "events": max(processed, 1), "invocations": processed,
        "avg_exec_ms": exec_ms / count if count else 0.0,
        "memory_mb": MEMORY_MB, "vcpu": 1.0, "pubsub_bytes": processed * 1000,
    })


def project_2d(clusters: list[dict]) -> np.ndarray:
    """Center micro-cluster (18 dimensi) diproyeksikan ke 2D dengan PCA, hanya untuk visual."""
    if len(clusters) < 3:
        return np.zeros((len(clusters), 2))
    x = np.array([np.asarray(c["LS"], float) / int(c["N"]) for c in clusters])
    x = x - x.mean(axis=0)
    _, _, vt = np.linalg.svd(x, full_matrices=False)
    return x @ vt[:2].T


# simpan riwayat throughput & instance untuk grafik elastisitas
def update_history(snap: dict, active: int) -> pd.DataFrame:
    hist = st.session_state.setdefault("history", [])
    if hist and snap["processed"] < hist[-1]["processed"]:
        hist.clear()  # Firestore baru di-reset: run baru
    rate = 0.0
    if hist:
        ref = hist[max(0, len(hist) - 3)]  # rata-rata ~3 refresh terakhir supaya grafik halus
        dt = snap["t"] - ref["t"]
        rate = (snap["processed"] - ref["processed"]) / dt if dt > 0 else 0.0
    hist.append({"t": snap["t"], "processed": snap["processed"], "rate": rate, "active": active})
    del hist[:-300]
    df = pd.DataFrame(hist)
    df["time"] = pd.to_datetime(df["t"], unit="s", utc=True)
    return df


# satu kartu angka di baris atas
def kpi(col, label: str, value: str, accent: bool = False) -> None:
    color = LIME if accent else WHITE
    col.markdown(
        f"<div style='font-family:\"Geist Mono\",monospace;font-size:.72rem;letter-spacing:.08em;"
        f"color:{GREY};text-transform:uppercase'>{label}</div>"
        f"<div style='font-family:\"Space Grotesk\",sans-serif;font-weight:700;font-size:2.1rem;"
        f"color:{color};line-height:1.15'>{value}</div>", unsafe_allow_html=True)


def accuracy_row(score: dict | None, evaluated: int) -> None:
    """Akurasi berjalan terhadap label kunci jawaban Loghub (hanya evaluasi)."""
    st.markdown("<div style='height:14px'></div>", unsafe_allow_html=True)
    c = st.columns(6)
    if not score or score["labeled_anomalies"] == 0:
        kpi(c[0], "Precision", "–")
        kpi(c[1], "Recall", "–")
        c[2].caption(f"Belum ada anomali berlabel di {evaluated:,} event yang sudah diproses "
                     "(atau log ini memang tanpa label, mis. Thunderbird).")
        return
    kpi(c[0], "Precision", f"{score['precision']:.1%}")
    kpi(c[1], "Recall", f"{score['recall']:.1%}", accent=True)
    kpi(c[2], "F1", f"{score['f1']:.2f}")
    kpi(c[3], "Anomali tertangkap", f"{score['tp']}/{score['labeled_anomalies']}", accent=True)
    kpi(c[4], "Alarm palsu (FP)", f"{score['fp']:,}")
    kpi(c[5], "Terlewat (FN)", f"{score['fn']:,}")
    st.caption(f"Dihitung dari {evaluated:,} event yang sudah diproses, terhadap label dataset "
               "(label tidak dipakai untuk deteksi). Bisa berubah selama stream berjalan.")


# gaya grafik seragam (latar gelap, font, margin)
def base_layout(fig: go.Figure, height: int) -> go.Figure:
    fig.update_layout(height=height, margin=dict(l=10, r=10, t=10, b=10),
                      paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
                      font=dict(color=GREY, family="Geist, sans-serif"),
                      legend=dict(orientation="h", y=1.08, x=0))
    fig.update_xaxes(gridcolor="#1E1E22", zeroline=False)
    fig.update_yaxes(gridcolor="#1E1E22", zeroline=False)
    return fig


# grafik elastisitas: throughput (putih) vs instance aktif (lime)
def elasticity_chart(df: pd.DataFrame) -> go.Figure:
    fig = go.Figure()
    fig.add_trace(go.Scatter(x=df["time"], y=df["rate"], name="events/detik diproses",
                             line=dict(color=WHITE, width=2)))
    fig.add_trace(go.Scatter(x=df["time"], y=df["active"], name="instance aktif",
                             line=dict(color=LIME, width=3, shape="hv"), yaxis="y2"))
    fig.update_layout(yaxis=dict(title="events/detik", rangemode="tozero"),
                      yaxis2=dict(title="instance", overlaying="y", side="right",
                                  rangemode="tozero", showgrid=False))
    return base_layout(fig, 320)


# peta micro-cluster 2D; lime = ditandai outlier, ukuran = jumlah event
def cluster_map(clusters: list[dict], reasons: dict[str, str]) -> go.Figure:
    xy = project_2d(clusters)
    n = np.array([int(c["N"]) for c in clusters])
    flagged = np.array([c["mc_id"] in reasons for c in clusters])
    fig = go.Figure()
    for mask, name, color in ((~flagged, "normal", GREY), (flagged, "ditandai", LIME)):
        if mask.any():
            fig.add_trace(go.Scatter(
                x=xy[mask, 0], y=xy[mask, 1], mode="markers", name=name,
                marker=dict(size=np.clip(6 + 4 * np.sqrt(n[mask]), 6, 60), color=color,
                            opacity=0.75 if name == "normal" else 0.95, line=dict(width=0)),
                text=[f"{c['mc_id']}<br>N={c['N']}<br>{reasons.get(c['mc_id'], 'normal')}"
                      for c, m in zip(clusters, mask) if m],
                hoverinfo="text"))
    fig.update_xaxes(showticklabels=False)
    fig.update_yaxes(showticklabels=False)
    return base_layout(fig, 320)


# 12 log terbaru; baris yang ditandai outlier berwarna lime
def log_tail(latest: list[dict], reasons: dict[str, str]) -> str:
    rows = []
    for row in latest:
        flagged = row["mc_id"] in reasons
        color = LIME if flagged else "#B8B8BD"
        mark = "●" if flagged else "·"
        text = str(row.get("raw", ""))
        raw = html.escape(text if len(text) <= 110 else "…" + text[-110:])  # pesan ada di ujung baris
        rows.append(f"<div style='color:{color};white-space:nowrap;overflow:hidden;text-overflow:ellipsis'>"
                    f"{mark} <span style='color:{GREY}'>#{row['event_id']:>6}</span> {raw}</div>")
    return ("<div style='font-family:\"Geist Mono\",monospace;font-size:.78rem;line-height:1.75;"
            "background:#17171A;border:1px solid #2A2A2E;border-radius:8px;padding:14px 16px'>"
            + ("".join(rows) or f"<span style='color:{GREY}'>menunggu event…</span>") + "</div>")


# seluruh isi dashboard, digambar ulang tiap 2 detik
@st.fragment(run_every=REFRESH_S)
def live_panel() -> None:
    try:
        snap = snapshot(firestore_client())
    except Exception as exc:  # jaringan putus sesaat: tampilkan, refresh berikutnya coba lagi
        st.warning(f"Gagal membaca Firestore: {exc}")
        return
    now = datetime.now(timezone.utc)
    active = active_instances(snap["instances"], now)
    df = update_history(snap, active)
    clusters = snap["clusters"]
    reasons = outlier_reason_map(clusters, eps=0.5, min_samples=2, min_weight=1,
                                 severity_threshold=0.9 * SEVERITY_WEIGHT) if len(clusters) >= 2 else {}
    flagged_events = sum(int(c["N"]) for c in clusters if c["mc_id"] in reasons)
    try:
        labeled = sync_labels(firestore_client(), snap["processed"])
    except Exception as exc:
        labeled = []
        st.warning(f"Gagal membaca label: {exc}")
    score = evaluate(labeled, set(reasons)) if labeled else None
    cost = running_cost(snap["processed"], snap["instances"])
    live = active > 0

    st.markdown(
        f"<span style='font-family:\"Geist Mono\",monospace;font-size:.8rem;letter-spacing:.1em;"
        f"color:{LIME if live else GREY}'>{'● LIVE' if live else '○ IDLE'} · refresh {REFRESH_S}s · "
        f"{now.strftime('%H:%M:%S')} UTC</span>", unsafe_allow_html=True)

    c = st.columns(6)
    kpi(c[0], "Events diproses", f"{snap['processed']:,}")
    kpi(c[1], "Throughput", f"{df['rate'].iloc[-1]:.0f}/s")
    kpi(c[2], "Instance aktif", f"{active}", accent=live)
    kpi(c[3], "Puncak instance", f"{int(df['active'].max())}")
    kpi(c[4], "Micro-cluster", f"{len(clusters)}")
    kpi(c[5], "Event ditandai", f"{flagged_events:,}", accent=True)
    accuracy_row(score, len(labeled))
    st.caption(f"Biaya berjalan (estimasi gross Cloud Run + Pub/Sub): ${cost['total_cost']:.6f}"
               f" · ≈ ${cost['cost_per_1m_events']:.2f} per 1 juta event")

    left, right = st.columns([3, 2])
    with left:
        st.subheader("Elastisitas")
        st.plotly_chart(elasticity_chart(df), use_container_width=True, key="elastic")
    with right:
        st.subheader("Peta micro-cluster")
        st.plotly_chart(cluster_map(clusters, reasons), use_container_width=True, key="map")

    left, right = st.columns([3, 2])
    with left:
        st.subheader("Aliran log terbaru")
        st.markdown(log_tail(snap["latest"], reasons), unsafe_allow_html=True)
    with right:
        st.subheader("Micro-cluster ditandai")
        table = sorted(({"mc_id": c["mc_id"], "N": int(c["N"]), "alasan": reasons[c["mc_id"]]}
                        for c in clusters if c["mc_id"] in reasons), key=lambda r: -r["N"])
        st.dataframe(pd.DataFrame(table, columns=["mc_id", "N", "alasan"]),
                     hide_index=True, use_container_width=True, height=330)


# judul + tema halaman, lalu panel live
def main() -> None:
    st.set_page_config(page_title="Oddstream · Live", layout="wide")
    st.markdown(f"<span style='font-family:\"Geist Mono\",monospace;color:{LIME};letter-spacing:.08em;"
                f"font-size:.85rem'>FORENSIC STREAM CLUSTERING</span>", unsafe_allow_html=True)
    st.title("Oddstream Live")
    st.markdown("Find the **:green[odd one]** in the stream, while it is still flowing.")
    live_panel()


main()

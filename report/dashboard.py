"""Streamlit forensic run dashboard: streamlit run report/dashboard.py"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pandas as pd
import plotly.express as px
import streamlit as st

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from common.config import CUSTODY_LOG, OUTPUT_DIR
from common.config import METRICS_JSON, OUTLIERS_CSV
from report.cost import estimate_cost

INSTANCES_PATH = OUTPUT_DIR / "instances.json"

# Fields the metric row / cost estimate read directly. Producer alone writes only
# events, rate, duration_s; the rest come from report/metrics.py.
METRIC_FIELDS = (
    "events", "duration_s", "invocations", "max_instances",
    "avg_exec_ms", "memory_mb", "pubsub_bytes",
)


# jumlah instance aktif dari waktu ke waktu (first_seen +1, last_seen -1)
def instance_timeline(rows: list[dict]) -> pd.DataFrame:
    points = []
    for row in rows:
        points.append((pd.to_datetime(row["first_seen"], utc=True), 1))
        points.append((pd.to_datetime(row["last_seen"], utc=True), -1))
    if not points:
        return pd.DataFrame(columns=["ts_utc", "active_observed"])
    frame = pd.DataFrame(points, columns=["ts_utc", "delta"]).sort_values("ts_utc")
    frame["active_observed"] = frame["delta"].cumsum().clip(lower=0)
    return frame


# event per detik selama instance aktif
def processing_rate(rows: list[dict], events: int) -> float | None:
    """events / span(first_seen..last_seen) from observed instance windows, or None."""
    stamps = [
        pd.to_datetime(row.get(key), utc=True)
        for row in rows
        for key in ("first_seen", "last_seen")
        if row.get(key)
    ]
    if not stamps or events <= 0:
        return None
    span_s = (max(stamps) - min(stamps)).total_seconds()
    if span_s <= 0:
        return None
    return events / span_s


# field metrics.json yang belum ada
def missing_metric_fields(metrics: dict) -> list[str]:
    return [field for field in METRIC_FIELDS if field not in metrics]


# baca instances.json kalau ada
def load_instances() -> tuple[list[dict] | None, pd.DataFrame | None]:
    if not INSTANCES_PATH.exists():
        return None, None
    rows = json.loads(INSTANCES_PATH.read_text(encoding="utf-8"))
    return rows, instance_timeline(rows)


# baris kartu angka: event, rate, instance, biaya
def render_metric_row(metrics: dict, rows: list[dict] | None,
                      timeline: pd.DataFrame | None) -> None:
    cost = estimate_cost(metrics)
    events = int(metrics["events"])
    duration = float(metrics["duration_s"])
    # Producer duration, not processing time: publish pacing only (lihat label).
    publish_rate = events / duration if duration > 0 else 0.0
    proc_rate = processing_rate(rows, events) if rows is not None else None
    peak_observed = (
        int(timeline["active_observed"].max())
        if timeline is not None and not timeline.empty else None
    )

    # Cloud Monitoring gives real max concurrency; Firestore document count only
    # counts unique instance IDs that ever appeared, so label it honestly.
    is_cloud = metrics.get("metrics_source") == "cloud-monitoring"
    instance_label = "Max instances" if is_cloud else "Instances used (observed)"

    columns = st.columns(4)
    columns[0].metric("Events", events)
    columns[1].metric("Publish rate (ev/s)", f"{publish_rate:.2f}")
    columns[2].metric(instance_label, int(metrics["max_instances"]))
    columns[3].metric("Estimated gross cost", f"${cost['total_cost']:.8f}")
    st.caption(f"Metrics source: {metrics.get('metrics_source', 'unspecified')}")
    if proc_rate is not None:
        st.caption(
            f"Processing rate (ev/s): {proc_rate:.2f} "
            "(events / first_seen..last_seen span in instances.json)"
        )
    if peak_observed is not None:
        st.caption(f"Observed peak concurrency (instance windows): {peak_observed}")


def render_metrics(rows: list[dict] | None, timeline: pd.DataFrame | None) -> None:
    """Metric row. Missing/partial metrics.json gives a warning, never fake zeros."""
    if not METRICS_JSON.exists():
        st.warning(
            f"Missing {METRICS_JSON}; run the pipeline first (producer + report/metrics.py). "
            "Panels below use whatever artifacts exist."
        )
        return
    metrics = json.loads(METRICS_JSON.read_text(encoding="utf-8"))
    missing = missing_metric_fields(metrics)
    if missing:
        st.warning(
            "metrics.json belum lengkap (kurang: " + ", ".join(missing) + "). "
            "Jalankan report/metrics.py setelah producer run; baris metrik dilewati."
        )
        return
    render_metric_row(metrics, rows, timeline)


# panel grafik instance, timeline outlier, dan status custody
def render_panels(timeline: pd.DataFrame | None) -> None:
    st.subheader("Observed instance windows")
    if timeline is not None:
        if timeline.empty:
            st.info("No instance records.")
        else:
            st.plotly_chart(px.line(timeline, x="ts_utc", y="active_observed"),
                            width="stretch")
    else:
        st.warning(f"Missing {INSTANCES_PATH}; run report/metrics.py.")

    st.subheader("Outliers and UTC timeline")
    if OUTLIERS_CSV.exists():
        outliers = pd.read_csv(OUTLIERS_CSV)
        st.dataframe(outliers, width="stretch")
        if not outliers.empty:
            outliers["ts_utc"] = pd.to_datetime(outliers["ts_utc"], utc=True)
            st.plotly_chart(
                px.scatter(outliers, x="ts_utc", y="event_id", color="reason",
                           hover_data=["raw", "label", "mc_id"]),
                width="stretch",
            )
    else:
        st.warning(f"Missing {OUTLIERS_CSV}; run detect/offline_dbscan.py.")

    st.subheader("Chain of custody")
    evidence = st.text_input("Read-only evidence path", str(ROOT / "data" / "BGL_2k.log"))
    if st.button("Verify custody"):
        try:
            result = subprocess.run(
                [sys.executable, str(ROOT / "protect" / "verify.py"), str(CUSTODY_LOG), evidence],
                cwd=ROOT, text=True, capture_output=True, timeout=30, check=False,
            )
            if result.returncode == 0 and result.stdout.strip() == "OK":
                st.success("Custody OK")
            else:
                st.error(result.stdout.strip() or result.stderr.strip() or "Verification failed")
        except (OSError, subprocess.TimeoutExpired) as exc:
            st.error(str(exc))


# seluruh halaman dashboard ringkasan satu run
def render() -> None:
    """Streamlit UI. Kept in a function so importing helpers has no side effects."""
    st.set_page_config(page_title="Forensic Stream Clustering", layout="wide")
    st.title("Stream Clustering Forensic Timeline")
    st.caption("Firestore instance windows are observational proxies; cloud max scaling comes from Monitoring.")
    rows, timeline = load_instances()
    render_metrics(rows, timeline)
    render_panels(timeline)


if __name__ == "__main__":
    render()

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


def render() -> None:
    """Streamlit UI. Kept in a function so importing the helper has no side effects."""
    st.set_page_config(page_title="Forensic Stream Clustering", layout="wide")
    st.title("Stream Clustering Forensic Timeline")
    st.caption("Firestore instance windows are observational proxies; cloud max scaling comes from Monitoring.")

    if not METRICS_JSON.exists():
        st.error(f"Missing {METRICS_JSON}; run the pipeline first.")
        st.stop()
    metrics = json.loads(METRICS_JSON.read_text(encoding="utf-8"))
    cost = estimate_cost(metrics)
    duration = float(metrics["duration_s"])
    throughput = float(metrics["events"]) / duration if duration > 0 else 0.0
    columns = st.columns(4)
    columns[0].metric("Events", int(metrics["events"]))
    columns[1].metric("Events/second", f"{throughput:.2f}")
    columns[2].metric("Max instances", int(metrics["max_instances"]))
    columns[3].metric("Estimated gross cost", f"${cost['total_cost']:.8f}")
    st.caption(f"Metrics source: {metrics.get('metrics_source', 'unspecified')}")

    st.subheader("Observed instance windows")
    if INSTANCES_PATH.exists():
        timeline = instance_timeline(json.loads(INSTANCES_PATH.read_text(encoding="utf-8")))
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


if __name__ == "__main__":
    render()

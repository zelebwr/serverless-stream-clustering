"""Gross Cloud Run request-based + Pub/Sub throughput estimate (before free tier)."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from common.config import METRICS_JSON

# https://cloud.google.com/run/pricing — request-based active-time pricing.
USD_PER_REQUEST = 0.40 / 1_000_000
USD_PER_VCPU_SECOND = 0.000024
USD_PER_GIB_SECOND = 0.0000025
# https://cloud.google.com/pubsub/pricing — Message Delivery Basic after 10 GiB/month free.
USD_PER_TIB_PUBSUB = 40.0


# INTI BIAYA: request + vCPU-detik + GiB-detik + Pub/Sub -> total & per 1 juta event
def estimate_cost(metrics: dict) -> dict:
    events = int(metrics["events"])
    invocations = int(metrics["invocations"])
    avg_seconds = float(metrics["avg_exec_ms"]) / 1000.0
    memory_gib = float(metrics["memory_mb"]) / 1024.0
    vcpu = float(metrics.get("vcpu", 1.0))
    pubsub_tib = float(metrics["pubsub_bytes"]) / (1024 ** 4)
    billed_seconds = invocations * avg_seconds

    request_cost = invocations * USD_PER_REQUEST
    memory_cost = billed_seconds * memory_gib * USD_PER_GIB_SECOND
    vcpu_cost = billed_seconds * vcpu * USD_PER_VCPU_SECOND
    pubsub_cost = pubsub_tib * USD_PER_TIB_PUBSUB
    total = request_cost + memory_cost + vcpu_cost + pubsub_cost
    return {
        "currency": "USD",
        "pricing_model": "gross-pay-as-you-go-before-free-tier",
        "events": events,
        "invocations": invocations,
        "request_cost": request_cost,
        "memory_cost": memory_cost,
        "vcpu_cost": vcpu_cost,
        "pubsub_cost": pubsub_cost,
        "total_cost": total,
        "cost_per_1m_events": total / events * 1_000_000 if events else 0.0,
        "sources": [
            "https://cloud.google.com/run/pricing",
            "https://cloud.google.com/pubsub/pricing",
        ],
    }


# CLI: baca metrics.json, tulis cost.json
def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--metrics", type=Path, default=METRICS_JSON)
    parser.add_argument("--output", type=Path, default=METRICS_JSON.with_name("cost.json"))
    args = parser.parse_args()
    metrics = json.loads(args.metrics.read_text(encoding="utf-8"))
    result = estimate_cost(metrics)
    args.output.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

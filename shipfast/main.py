"""T10: the pipeline.

    python -m shipfast.main --data data --out out --api-url http://localhost:8000 --api-key dev-key [--dsn ...]
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import Counter
from pathlib import Path

import pandas as pd

from .api import ApiClient
from .cleaning import clean_shipments, load_reference, read_shipments
from .events import delivery_metrics, read_events
from .report import carrier_report


def write_csv(path, frame, **precision):
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(frame.columns)
        for row in frame.itertuples(index=False, name=None):
            fields = []
            for key, value in zip(frame.columns, row):
                if pd.isna(value):
                    fields.append("")
                elif key in precision:
                    fields.append(format(value, f".{precision[key]}f"))
                elif key == "on_time":
                    fields.append(str(value).lower())
                elif key in {"created_at", "updated_at", "delivered_at"}:
                    fields.append(value.strftime("%Y-%m-%d %H:%M:%S"))
                elif key == "promised_date":
                    fields.append(value.isoformat())
                else:
                    fields.append(value)
            writer.writerow(fields)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--api-url", required=True)
    ap.add_argument("--api-key", required=True)
    ap.add_argument("--dsn", help="optional: also load the clean shipments into PostgreSQL")
    a = ap.parse_args(argv)
    data, out = Path(a.data), Path(a.out)
    carriers, cities = load_reference(data)
    raw = read_shipments(data / "shipments.csv")
    clean, rejects = clean_shipments(raw, carriers, cities)
    events, stats = read_events(data / "events")
    metrics = delivery_metrics(clean, events)
    api = ApiClient(a.api_url, a.api_key)
    report = carrier_report(clean, metrics, carriers, api.get_rate)
    customers = api.get_all_customers()
    if a.dsn:
        from .load import load_shipments
        load_shipments(clean, a.dsn)

    out.mkdir(parents=True, exist_ok=True)
    write_csv(out / "clean_shipments.csv", clean, weight_kg=3, cost=2)
    write_csv(out / "rejects.csv", rejects)
    write_csv(out / "delivery_metrics.csv", metrics, transit_hours=2)
    write_csv(out / "carrier_report.csv", report, on_time_rate=4, avg_transit_hours=2, revenue_usd=2)
    summary = {
        "rows_read": len(raw), "clean": len(clean), "rejected": len(rejects),
        "rejects_by_reason": Counter(rejects["reason"]), "events": stats,
        "customers": len(customers),
    }
    (out / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())

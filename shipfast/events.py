"""Tracking event ingestion and delivery metrics."""
import json
from pathlib import Path

import pandas as pd

from .parsing import parse_datetime

FIELDS = ["event_id", "shipment_id", "type", "ts"]


def read_events(folder) -> tuple[pd.DataFrame, dict]:
    stats = dict(files=0, lines=0, bad_lines=0, duplicates=0, events=0)
    unique = {}
    for path in sorted(Path(folder).glob("*.jsonl")):
        if not path.is_file():
            continue
        stats["files"] += 1
        with path.open(encoding="utf-8") as stream:
            for line in stream:
                if not line.strip():
                    continue
                stats["lines"] += 1
                try:
                    item = json.loads(line)
                    if not isinstance(item, dict) or not all(
                        isinstance(item.get(k), str) and item[k].strip() for k in FIELDS
                    ):
                        raise ValueError
                    stamp = parse_datetime(item["ts"])
                except ValueError:
                    stats["bad_lines"] += 1
                    continue
                eid = item["event_id"]
                if eid in unique:
                    stats["duplicates"] += 1
                else:
                    unique[eid] = (eid, item["shipment_id"], item["type"], stamp)
    stats["events"] = len(unique)
    rows = sorted(unique.values(), key=lambda row: (row[3], row[0]))
    return pd.DataFrame(rows, columns=FIELDS), stats


def delivery_metrics(clean: pd.DataFrame, events: pd.DataFrame) -> pd.DataFrame:
    created = {s.shipment_id: s.created_at for s in clean.itertuples(index=False)
               if s.status != "cancelled"}
    first = {}
    for event in events.itertuples(index=False):
        sid = event.shipment_id
        if event.type == "delivered" and sid in created and event.ts >= created[sid]:
            first[sid] = min(event.ts, first.get(sid, event.ts))

    rows = []
    for s in clean.itertuples(index=False):
        delivered = first.get(s.shipment_id)
        hours = on_time = None
        if delivered is not None:
            hours = round((delivered - s.created_at).total_seconds() / 3600, 2)
            if pd.notna(s.promised_date):
                on_time = delivered.date() <= s.promised_date
        rows.append((s.shipment_id, delivered, hours, on_time))
    columns = ["shipment_id", "delivered_at", "transit_hours", "on_time"]
    return pd.DataFrame(sorted(rows), columns=columns, dtype=object)

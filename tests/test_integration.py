"""End-to-end checks on synthetic data. Use a disposable database for SHIPFAST_TEST_DSN."""
import csv
import json
import os
import subprocess
import sys
import threading
from datetime import datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import pandas as pd
import psycopg
import pytest

from mock_api.server import make_server
from shipfast.cleaning import CLEAN_COLUMNS, clean_shipments
from shipfast.events import delivery_metrics, read_events
from shipfast.load import load_shipments
from shipfast.report import carrier_report


CARRIERS = [{"code": "AA", "name": "Alpha", "active": False},
            {"code": "BB", "name": "Beta", "active": True}]
CITIES = {"Tashkent": ["toshkent"], "Nukus": []}


def row(sid, **changes):
    record = dict(zip(CLEAN_COLUMNS, [
        sid, "90-123-45-67", " aa ", " TOSHKENT ", "nukus", "2026-11-03T18:00:00Z",
        "04.11.2026", "1500g", "$12.50", " usd ", "In-Transit", "2026-11-04 10:00:00"
    ]))
    return {**record, **changes}


def test_version_order_and_rejection_priority():
    records = [row(" A "), row("A", cost="0", weight_kg="bad"),
               row("B", created_at="", cost="0"), row("  "), row("C", carrier_code="X"),
               row("C", updated_at="2026-11-01 00:00:00"), row("D", dest_city="?", status="?"),
               row("E", status="bad"), row("F", cost="-1"), row("G", promised_date="")]
    clean, errors = clean_shipments(pd.DataFrame(records), CARRIERS, CITIES)
    assert list(clean.shipment_id) == ["G"]
    assert clean.iloc[0].promised_date is None
    assert list(errors.itertuples(index=False, name=None)) == [
        (2, "A", "BAD_WEIGHT"), (3, "B", "BAD_DATE"), (4, "", "MISSING_ID"),
        (5, "C", "UNKNOWN_CARRIER"), (7, "D", "UNKNOWN_CITY"),
        (8, "E", "BAD_STATUS"), (9, "F", "BAD_COST")]


def test_empty_inputs(tmp_path):
    clean, errors = clean_shipments(pd.DataFrame(columns=CLEAN_COLUMNS), CARRIERS, CITIES)
    events, stats = read_events(tmp_path)
    metrics = delivery_metrics(clean, events)
    assert clean.empty and errors.empty and metrics.empty and not any(stats.values())
    report = carrier_report(clean, metrics, CARRIERS, None)
    assert list(report.shipments) == [0, 0]
    assert report.on_time_rate.isna().all()


def test_currency_and_delivery_denominators():
    clean, _ = clean_shipments(pd.DataFrame([
        row("a", currency="UZS", cost="12500"),
        row("b", currency="KZT", cost="500", promised_date=""),
        row("c", promised_date="2026-11-03"), row("d", status="Canceled")
    ]), CARRIERS, CITIES)
    events = pd.DataFrame([{"shipment_id": sid, "type": "delivered",
                            "ts": datetime(2026, 11, 4, 1)} for sid in "abcd"])
    metrics = delivery_metrics(clean, events)
    calls = []
    def rate(day, currency):
        calls.append((day.isoformat(), currency))
        return {"UZS": 12500, "KZT": 500, "USD": 1}[currency]
    result = carrier_report(clean, metrics, CARRIERS, rate)
    assert calls == [("2026-11-03", c) for c in ("UZS", "KZT", "USD")]
    assert result.iloc[0].tolist() == ["AA", "Alpha", 3, 3, 0.5, 2.0, 14.5]


def test_cli(tmp_path):
    data, out = tmp_path / "input", tmp_path / "out"
    folder = data / "events"
    folder.mkdir(parents=True)
    for name, value in [("carriers", {"carriers": CARRIERS}), ("cities", CITIES)]:
        (data / f"{name}.json").write_text(json.dumps(value), encoding="utf8")
    sid = uuid4().hex
    cancelled = sid + "-cancelled"
    with (data / "shipments.csv").open("w", newline="", encoding="utf8") as f:
        writer = csv.DictWriter(f, fieldnames=CLEAN_COLUMNS)
        writer.writeheader()
        writer.writerows([row(sid), row(cancelled, status="Canceled", promised_date="", customer_phone=""),
                          row("bad", cost="0")])

    def event(eid, stamp, shipment=sid):
        return json.dumps(dict(event_id=eid, shipment_id=shipment, type="delivered", ts=stamp))
    (folder / "b.jsonl").write_text(event("x", "2026-11-03T18:30Z"), encoding="utf8")
    (folder / "a.jsonl").write_text("\n".join([
        "", "{", "[]", "{}", event("x", "broken"), event("x", "2026-11-03T22:00+03:00"),
        event("early", "2026-11-03T17:59Z"), event("late", "2026-11-06T12:00Z"),
        event("y", "2026-11-04T10:00Z", cancelled)]), encoding="utf8")
    (folder / "ignore.txt").write_text("invalid", encoding="utf8")
    dsn = os.getenv("SHIPFAST_TEST_DSN")
    with make_server(0, flaky=False) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            args = [sys.executable, "-m", "shipfast.main", "--data", str(data), "--out", str(out),
                    "--api-url", f"http://127.0.0.1:{server.server_port}", "--api-key", "dev-key"]
            if dsn:
                args.extend(["--dsn", dsn])
            subprocess.run(args, check=True, timeout=60)
        finally:
            server.shutdown()
            thread.join()
    summary = json.loads((out / "summary.json").read_text(encoding="utf8"))
    assert summary == dict(rows_read=3, clean=2, rejected=1, rejects_by_reason={"BAD_COST": 1},
                           events=dict(files=2, lines=9, bad_lines=4, duplicates=1, events=4),
                           customers=2500)
    def read(name):
        with (out / f"{name}.csv").open(encoding="utf8", newline="") as f:
            return list(csv.reader(f))[1:]
    assert read("delivery_metrics") == [[sid, "2026-11-04 00:00:00", "1.00", "true"],
                                        [cancelled, "", "", ""]]
    assert read("carrier_report") == [["AA", "Alpha", "1", "1", "1.0000", "1.00", "12.50"],
                                      ["BB", "Beta", "0", "0", "", "", "0.00"]]
    assert read("rejects") == [["3", "bad", "BAD_COST"]]
    assert read("clean_shipments")[0][5:10] == ["2026-11-03 23:00:00", "2026-11-04",
                                                "1.500", "12.50", "USD"]
    if dsn:
        with psycopg.connect(dsn) as conn:
            assert conn.execute("SELECT customer_phone, promised_date FROM shipfast.shipments "
                                "WHERE shipment_id=%s", (cancelled,)).fetchall() == [(None, None)]


def test_postgres_version_guard():
    dsn = os.getenv("SHIPFAST_TEST_DSN")
    if not dsn:
        pytest.skip("Set SHIPFAST_TEST_DSN to a disposable PostgreSQL database")
    sid = uuid4().hex
    clean, _ = clean_shipments(pd.DataFrame([row(sid)]), CARRIERS, CITIES)
    stamp = clean.at[0, "updated_at"]
    for delta, cost, expected in [(0, "12.50", "12.50"), (0, "12.50", "12.50"),
                                  (0, "99.00", "12.50"), (-1, "98.00", "12.50"),
                                  (1, "17.25", "17.25"), (0, "88.00", "17.25")]:
        clean.at[0, "cost"] = Decimal(cost)
        clean.at[0, "updated_at"] = stamp + timedelta(seconds=delta)
        load_shipments(clean, dsn)
        with psycopg.connect(dsn) as conn:
            result = conn.execute("SELECT cost, weight_kg FROM shipfast.shipments "
                                  "WHERE shipment_id=%s", (sid,)).fetchall()
            assert result == [(Decimal(expected), Decimal("1.500"))]

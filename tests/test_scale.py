"""Run the CLI at public dataset scale without publishing the source data."""
import csv
import json
import os
import subprocess
import sys
import threading
import time
from datetime import date, timedelta
from uuid import uuid4

from mock_api.server import make_server
from shipfast.cleaning import CLEAN_COLUMNS


def test_full_scale_cli(tmp_path, capsys):
    data = tmp_path / "input"
    events = data / "events"
    events.mkdir(parents=True)
    carriers = [{"code": f"C{i}", "name": f"Carrier {i}"} for i in range(6)]
    (data / "carriers.json").write_text(json.dumps({"carriers": carriers}), encoding="utf8")
    (data / "cities.json").write_text('{"Tashkent":["toshkent"],"Nukus":[]}', encoding="utf8")
    prefix = uuid4().hex[:12]
    days = [(date(2026, 11, 1) + timedelta(days=i)).isoformat() for i in range(30)]
    with (data / "shipments.csv").open("w", newline="", encoding="utf8") as f:
        writer = csv.writer(f)
        writer.writerow(CLEAN_COLUMNS)
        for n in range(35680):
            i = n % 30038
            day = days[i % 30]
            writer.writerow([f"{prefix}-{i}", "", f"C{i % 5}", "toshkent", "Nukus",
                             day + "T10:00:00Z", day, "1500g", "12,500" if i < 28068 else "0",
                             ("UZS", "KZT", "USD")[(i // 30) % 3], "In Transit", day + " 16:00:00"])
    for part in range(44):
        with (events / f"{part:02}.jsonl").open("w", encoding="utf8") as f:
            for n in range(part, 113140, 44):
                if n >= 112877:
                    f.write("{\n")
                    continue
                eid = n % 109537
                i = eid % 28068
                item = dict(event_id=f"E{eid}", shipment_id=f"{prefix}-{i}",
                            type="delivered" if eid < 28068 else "picked_up",
                            ts=days[i % 30] + "T13:00:00Z")
                f.write(json.dumps(item) + "\n")

    out = tmp_path / "result"
    with make_server(0, flaky=True) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        args = [sys.executable, "-m", "shipfast.main", "--data", str(data), "--out", str(out),
                "--api-url", f"http://127.0.0.1:{server.server_port}", "--api-key", "dev-key"]
        if os.getenv("SHIPFAST_TEST_DSN"):
            args.extend(["--dsn", os.environ["SHIPFAST_TEST_DSN"]])
        try:
            start = time.perf_counter()
            subprocess.run(args, check=True, timeout=45)
            elapsed = time.perf_counter() - start
        finally:
            server.shutdown()
            thread.join()
    with capsys.disabled():
        print(f"ShipFast CLI elapsed: {elapsed:.2f}s, PostgreSQL: {'--dsn' in args}", flush=True)
    assert elapsed < 45
    summary = json.loads((out / "summary.json").read_text(encoding="utf8"))
    assert summary == dict(rows_read=35680, clean=28068, rejected=1970, customers=2500,
                           rejects_by_reason={"BAD_COST": 1970},
                           events=dict(files=44, lines=113140, bad_lines=263,
                                       duplicates=3340, events=109537))
    with (out / "carrier_report.csv").open(encoding="utf8", newline="") as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == 6
    assert sum(int(r["delivered"]) for r in rows) == 28068
    assert all(r["avg_transit_hours"] == "3.00" for r in rows[:5])

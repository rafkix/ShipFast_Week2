"""Integration checks using the public dataset and the supplied local API."""
import csv
import json
import tempfile
import threading
import unittest
from pathlib import Path

from mock_api.server import make_server
from shipfast.main import main


@unittest.skipUnless(Path("data/shipments.csv").exists(), "Public dataset not installed")
class PipelineTest(unittest.TestCase):
    def test_public_export(self):
        with tempfile.TemporaryDirectory() as tmp, make_server(0, flaky=False) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            out = Path(tmp) / "result"
            try:
                code = main(["--data", "data", "--out", str(out), "--api-key", "dev-key",
                             "--api-url", f"http://127.0.0.1:{server.server_port}"])
            finally:
                server.shutdown()
                thread.join()
            self.assertEqual(code, 0)
            summary = json.loads((out / "summary.json").read_text(encoding="utf-8"))
            self.assertEqual(summary["rows_read"], 35680)
            self.assertEqual(summary["clean"], 28068)
            self.assertEqual(summary["rejected"], 1970)
            self.assertEqual(summary["rejects_by_reason"]["BAD_COST"], 257)
            self.assertEqual(summary["customers"], 2500)
            stats = summary["events"]
            self.assertEqual(stats["lines"], stats["events"] + stats["duplicates"] + stats["bad_lines"])
            for filename, expected in [("clean_shipments", 28068), ("delivery_metrics", 28068),
                                       ("rejects", 1970), ("carrier_report", 6)]:
                with (out / f"{filename}.csv").open(encoding="utf-8", newline="") as f:
                    self.assertEqual(sum(1 for _ in csv.DictReader(f)), expected)

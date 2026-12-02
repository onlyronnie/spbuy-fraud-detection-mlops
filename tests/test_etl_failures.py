"""PBI-38 tests: ETL failures, reruns and honest status reports (input and data stages).

Each test runs the real batch command (`python -m src.etl.cli`) against a local HTTP
server that serves the PBI-47 practice batches, and records one row of the test matrix:
stage, expected and actual state, database changes, task status (exit code) and message.
The database is replaced by a guard that fails the test if any stage tries to connect.

RDS and MLflow outages, and a failure after a committed RDS load, need PBI-31 (#356) and
the retraining stage; they are listed as pending in docs/etl_test_matrix.md (#238).

Set ETL_MATRIX_OUT=<file.csv> to save the recorded rows as evidence.
"""

import contextlib
import csv
import io
import json
import os
import socket
import sys
import tempfile
import threading
import unittest
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.etl.cli import main  # noqa: E402

FIXTURES = ROOT / "tests" / "fixtures" / "batches"
MANIFEST = json.loads((FIXTURES / "manifest.json").read_text(encoding="utf-8"))["batches"]
HTML_PAGE = b"<!DOCTYPE html><html><body>Sign in</body></html>"
MATRIX = []


class Handler(SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        if self.path == "/login.csv":            # a sharing link that returns a web page
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(HTML_PAGE)))
            self.end_headers()
            self.wfile.write(HTML_PAGE)
            return
        super().do_GET()


def unused_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def no_database(*args, **kwargs):
    raise AssertionError("a failed or validate-only run must not connect to RDS")


def tearDownModule():
    out = os.environ.get("ETL_MATRIX_OUT")
    if out and MATRIX:
        Path(out).parent.mkdir(parents=True, exist_ok=True)
        with open(out, "w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(MATRIX[0]))
            writer.writeheader()
            writer.writerows(MATRIX)


class EtlFailureTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), partial(Handler, directory=str(FIXTURES)))
        cls.base = f"http://127.0.0.1:{cls.server.server_address[1]}"
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.out = Path(self.tmp.name)
        guard = mock.patch("src.db.connection.get_engine", side_effect=no_database)
        self.db = guard.start()
        self.addCleanup(guard.stop)

    def tearDown(self):
        self.tmp.cleanup()

    def urls(self, batch, **override):
        urls = {name: f"{self.base}/{name}_{batch}.csv" for name in ("customers", "orders", "labels")}
        urls.update(override)
        return urls

    def run_batch(self, urls, batch_id=None):
        """Run the batch command once. Returns exit code, all text, run folder or None, status."""
        before = set(self.out.iterdir())
        argv = [f"--{name}-url={url}" for name, url in urls.items()]
        argv += [f"--out-dir={self.out}", "--timeout=5"]
        if batch_id:
            argv.append(f"--batch-id={batch_id}")
        stdout = io.StringIO()
        with self.assertLogs("spbuy.etl", level="INFO") as logs, contextlib.redirect_stdout(stdout):
            code = main(argv)
        new = sorted(set(self.out.iterdir()) - before)
        folder = new[0] if new else None
        status = (json.loads((folder / "run_status.json").read_text(encoding="utf-8"))
                  if folder and (folder / "run_status.json").is_file() else None)
        self.db.assert_not_called()
        return code, "\n".join(logs.output) + "\n" + stdout.getvalue(), folder, status

    def record(self, case, stage, expected, code, text, status):
        """One matrix row; the message is the first error line, or run_status.json's message."""
        errors = [line.split("|")[-1].strip() for line in text.splitlines() if line.startswith("ERROR")]
        MATRIX.append({
            "case": case, "stage": stage, "expected": expected,
            "actual": status["status"] if status else "rejected, nothing kept",
            "database_changes": "none (no connection made)",
            "task_status": f"exit {code}",
            "message": (status["message"] if status else errors[0] if errors else "")[:160],
        })

    # --- Invalid URLs (download stage): batch stops, nothing kept, exit 1 ----------

    def test_url_with_wrong_scheme_is_rejected_before_download(self):
        code, text, folder, _ = self.run_batch(self.urls("practice_valid", orders="ftp://example.com/orders.csv"),
                                         batch_id="practice_valid")
        self.assertEqual((code, folder), (1, None))
        self.assertIn("Nothing was kept", text)
        self.record("F01a URL is not http(s)", "download", "rejected, nothing kept", code, text, None)

    def test_missing_file_404_stops_the_batch(self):
        code, text, folder, _ = self.run_batch(self.urls("practice_valid", labels=f"{self.base}/nope.csv"),
                                         batch_id="practice_valid")
        self.assertEqual((code, folder), (1, None))
        self.assertIn("404", text)
        self.record("F01b URL returns 404", "download", "rejected, nothing kept", code, text, None)

    def test_unreachable_host_stops_the_batch(self):
        dead = f"http://127.0.0.1:{unused_port()}/customers_practice_valid.csv"
        code, text, folder, _ = self.run_batch(self.urls("practice_valid", customers=dead))
        self.assertEqual((code, folder), (1, None))
        self.record("F01c host unreachable", "download", "rejected, nothing kept", code, text, None)

    def test_web_page_instead_of_csv_stops_the_batch(self):
        code, text, folder, _ = self.run_batch(self.urls("practice_valid", orders=f"{self.base}/login.csv"),
                                               batch_id="practice_valid")
        self.assertEqual((code, folder), (1, None))
        self.record("F01d URL returns a web page", "download", "rejected, nothing kept", code, text, None)

    # --- Missing columns (validation stage): fatal, exit 2, report kept --------------

    def test_missing_columns_reject_the_whole_batch(self):
        code, text, folder, status = self.run_batch(self.urls("practice_missing_column"))
        self.assertEqual(code, 2)
        self.assertEqual(status["status"], "rejected")
        self.assertEqual(status["rds_changes"], "none")
        self.assertIn("payment_method", status["message"])
        self.assertIn("is_fraud", status["message"])
        self.assertTrue((folder / "validation_report.csv").is_file())
        self.assertNotIn("VALIDATED", text)
        self.record("F02 required columns missing", "validate", "rejected before cleaning/RDS",
                    code, text, status)

    # --- Conflicting IDs and other bad rows: rows rejected, not the batch ---------

    def test_conflicting_ids_reject_rows_not_the_batch(self):
        code, text, folder, status = self.run_batch(self.urls("practice_invalid_rows"))
        expected = sum(MANIFEST["practice_invalid_rows"]["expected_cleaner"]["rejected"].values())
        self.assertEqual(code, 0)
        self.assertIn(f"rows_to_reject={expected}", text)
        with open(folder / "validation_report.csv", encoding="utf-8") as handle:
            report = {(r["file"], r["check"]): r for r in csv.DictReader(handle)}
        self.assertEqual(report[("labels", "key.conflicting_duplicate")]["affected"], "2")
        self.assertEqual(report[("labels", "key.conflicting_duplicate")]["status"], "reject_rows")
        self.assertEqual(status["status"], "validated")
        self.record("F03 conflicting IDs + bad rows", "validate",
                    f"validated, {expected} rows to reject", code, text, status)

    def test_a_row_with_two_problems_is_counted_once(self):
        """Veron's review of #367: blank customer_id AND invalid is_fraud on the same label."""
        from src.data.validate import read_batch, validate_frames
        from src.etl.cli import rows_to_reject
        frames, problems = read_batch(FIXTURES, "practice_valid")
        labels = frames["labels"].copy()
        labels.loc[labels.index[0], ["customer_id", "is_fraud"]] = ["", "7"]
        frames["labels"] = labels
        self.assertEqual(rows_to_reject(validate_frames(frames, "two_problems", problems)), 1)

    # --- Repeated batches -------------------------------------------------------

    def test_repeated_rows_in_a_batch_are_flagged_not_rejected(self):
        code, text, folder, status = self.run_batch(self.urls("practice_repeat"))
        self.assertEqual(code, 0)
        self.assertIn("rows_to_reject=0", text)
        with open(folder / "validation_report.csv", encoding="utf-8") as handle:
            report = {(r["file"], r["check"]): r for r in csv.DictReader(handle)}
        dropped = MANIFEST["practice_repeat"]["expected_cleaner"]["dropped"]["orders"]
        self.assertEqual(report[("orders", "key.exact_duplicate")]["affected"], str(dropped))
        self.assertEqual(report[("orders", "key.exact_duplicate")]["status"], "flag")
        self.record("F04a repeated rows inside a batch", "validate",
                    f"validated, {dropped} exact duplicates flagged", code, text, status)

    def test_same_batch_twice_gets_one_batch_id_and_two_separate_runs(self):
        first = self.run_batch(self.urls("practice_valid"))
        second = self.run_batch(self.urls("practice_valid"))
        self.assertEqual((first[0], second[0]), (0, 0))
        self.assertNotEqual(first[2], second[2], "each run keeps its own folder")
        self.assertEqual(first[3]["batch_id"], second[3]["batch_id"])
        self.assertNotEqual(first[3]["execution_id"], second[3]["execution_id"])
        for _, _, folder, status in (first, second):
            self.assertEqual(status["rds_changes"], "none")
        self.record("F04b same batch submitted twice", "download + validate",
                    "same batch_id, new execution_id, RDS untouched", second[0], second[1], second[3])

    # --- Misleading success (T04) ---------------------------------------------------

    def test_validate_only_run_never_reports_ok_or_loaded(self):
        code, text, folder, status = self.run_batch(self.urls("practice_valid"))
        self.assertEqual(code, 0)
        self.assertNotIn("OK batch_id", text)
        self.assertIn("VALIDATED batch_id=practice_valid", text)
        self.assertIn("Not run yet:", text)
        self.assertIn("Nothing was written to RDS", text)
        self.assertEqual(status["stage_reached"], "validate")
        self.assertEqual(status["stages_done"], ["download", "validate"])
        self.assertTrue(status["stages_not_run"])
        self.assertNotIn(status["status"], {"ok", "loaded", "success"})
        self.record("F05 valid batch, later stages not built", "validate",
                    "validated (not OK or loaded)", code, text, status)

    def test_every_rejected_run_says_why(self):
        for batch, override, expected_code in [
                ("practice_valid", {"labels": f"{self.base}/labels_nope.csv"}, 1),
                ("practice_missing_column", {}, 2)]:
            with self.subTest(batch=batch):
                code, text, _, _ = self.run_batch(self.urls(batch, **override))
                self.assertEqual(code, expected_code)
                self.assertRegex(text, r"ERROR:spbuy\.etl:Batch rejected.*\S")
                self.assertNotIn("VALIDATED", text)


if __name__ == "__main__":
    unittest.main()

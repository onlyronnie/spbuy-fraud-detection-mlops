"""PBI-27 tests: three-URL batch command, downloads and rejections.

A local HTTP server serves the PBI-47 practice CSVs plus broken files, so the
tests need no internet or AWS access.
"""

import contextlib
import json
import io
import hashlib
import socket
import sys
import tempfile
import threading
import time
import unittest
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.data.clean import load_batch  # noqa: E402
from src.etl.cli import (BatchInputError, batch_id_from_urls, download_batch,  # noqa: E402
                         main, new_execution_id)

FIXTURES = ROOT / "tests" / "fixtures" / "batches"
BROKEN = {
    "empty.csv": b"",
    "blank_lines.csv": b"\r\n  \r\n",
    "header_only.csv": b"country_code,order_id,customer_id,is_fraud\r\n",
    "page.csv": b"<!DOCTYPE html><html><body>Sign in</body></html>",
    "binary.csv": bytes(range(256)) * 4,
    "bad_quotes.csv": b'a,b\r\n"unclosed,1\r\n',
    "one_column.csv": b"just some text\r\nmore text\r\n",
}


class Handler(SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        name = self.path.lstrip("/")
        if name.startswith("slow/"):
            time.sleep(2)
            self.path = "/" + name[len("slow/"):]
        if name in BROKEN:
            body = BROKEN[name]
            self.send_response(200)
            self.send_header("Content-Type", "text/csv")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        super().do_GET()


class QuietServer(ThreadingHTTPServer):
    def handle_error(self, request, client_address):
        pass   # the timeout test closes its connection early; that is expected


def unused_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class DownloadTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = QuietServer(("127.0.0.1", 0),
                                         partial(Handler, directory=str(FIXTURES)))
        cls.base = f"http://127.0.0.1:{cls.server.server_address[1]}"
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.out = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def urls(self, batch="practice_valid", **override):
        urls = {name: f"{self.base}/{name}_{batch}.csv" for name in ("customers", "orders", "labels")}
        urls.update(override)
        return urls

    def assert_rejected(self, pattern, urls, **kwargs):
        with self.assertRaisesRegex(BatchInputError, pattern):
            download_batch(urls, out_dir=self.out, **kwargs)
        self.assertEqual(list(self.out.iterdir()), [], "nothing partial may be kept")

    # --- T01: command, batch ID, execution ID -------------------------------
    def test_downloads_all_three_files_for_the_cleaner(self):
        result = download_batch(self.urls(), out_dir=self.out)
        self.assertEqual(result.batch_id, "practice_valid")
        self.assertEqual({n: f.rows for n, f in result.files.items()},
                         {"customers": 190, "orders": 200, "labels": 200})
        for name, info in result.files.items():
            self.assertTrue(info.path.is_file())
            self.assertEqual(info.path.read_bytes(), (FIXTURES / info.path.name).read_bytes())
        frames = load_batch(result.folder, result.batch_id)      # what PBI-28/31 will read
        self.assertEqual(len(frames["orders"]), 200)

    def test_batch_id_from_file_names_or_argument(self):
        self.assertEqual(batch_id_from_urls(self.urls("practice_dirty")), "practice_dirty")
        mixed = self.urls(orders=f"{self.base}/orders_practice_dirty.csv")
        with self.assertRaisesRegex(BatchInputError, "pass --batch-id"):
            batch_id_from_urls(mixed)
        result = download_batch(mixed, batch_id="mixed_test", out_dir=self.out)
        self.assertTrue((result.folder / "orders_mixed_test.csv").is_file())

    def test_bad_batch_id_or_url_rejected_before_download(self):
        self.assert_rejected("Batch ID", self.urls(), batch_id="../etc")
        self.assert_rejected("orders: not an http", self.urls(orders="ftp://x/orders_a.csv"),
                             batch_id="a")
        self.assert_rejected("labels: not an http", self.urls(labels=""), batch_id="a")

    def test_execution_id_unique_per_run(self):
        ids = {new_execution_id() for _ in range(200)}
        self.assertEqual(len(ids), 200)
        first = download_batch(self.urls(), out_dir=self.out)
        second = download_batch(self.urls(), out_dir=self.out)
        self.assertNotEqual(first.execution_id, second.execution_id)
        self.assertNotEqual(first.folder, second.folder)

    def test_command_logs_batch_url_hashes_and_execution_id(self):
        output = io.StringIO()
        with contextlib.redirect_stdout(output), self.assertLogs("spbuy.etl", "INFO") as logs:
            code = main(["--customers-url", self.urls()["customers"],
                         "--orders-url", self.urls()["orders"],
                         "--labels-url", self.urls()["labels"], "--out-dir", str(self.out)])
        text = "\n".join(logs.output)
        self.assertEqual(code, 0)
        self.assertIn("VALIDATED batch_id=practice_valid", output.getvalue())
        self.assertRegex(text, r"Batch start \| batch_id=practice_valid \| execution_id=\d{8}T\d{6}Z-")
        for url in self.urls().values():
            self.assertIn(hashlib.sha256(url.encode()).hexdigest(), text)
            self.assertNotIn(url, text)

    # --- T02: failures stop the whole batch ------------------------------------
    def test_http_error(self):
        self.assert_rejected(r"orders: download failed, HTTP 404",
                             self.urls(orders=f"{self.base}/orders_missing.csv"), batch_id="b")

    def test_unreachable_host(self):
        self.assert_rejected("customers: cannot reach URL",
                             self.urls(customers=f"http://127.0.0.1:{unused_port()}/c.csv"),
                             batch_id="b", timeout=5)

    def test_timeout(self):
        self.assert_rejected("labels: download timed out",
                             self.urls(labels=f"{self.base}/slow/labels_practice_valid.csv"),
                             batch_id="b", timeout=0.5)

    def test_empty_and_unreadable_files(self):
        cases = {"empty.csv": "file is empty", "blank_lines.csv": "file is empty",
                 "header_only.csv": "no data rows", "page.csv": "looks like a web page",
                 "binary.csv": "not UTF-8|binary", "bad_quotes.csv": "not a readable CSV",
                 "one_column.csv": "no proper header"}
        for name, reason in cases.items():
            with self.subTest(file=name):
                self.assert_rejected(f"labels: .*({reason})",
                                     self.urls(labels=f"{self.base}/{name}"), batch_id="b")

    def test_a_later_failure_removes_files_already_downloaded(self):
        # customers and orders download fine, labels fails: no folder is left behind.
        self.assert_rejected("labels", self.urls(labels=f"{self.base}/empty.csv"), batch_id="b")

    def test_command_exit_code_and_message_on_failure(self):
        with self.assertLogs("spbuy.etl", "INFO") as logs:
            code = main(["--customers-url", self.urls()["customers"],
                         "--orders-url", f"{self.base}/orders_missing.csv",
                         "--labels-url", self.urls()["labels"],
                         "--batch-id", "b", "--out-dir", str(self.out)])
        text = "\n".join(logs.output)
        self.assertEqual(code, 1)
        self.assertIn("Batch rejected", text)
        self.assertIn("orders: download failed, HTTP 404", text)
        self.assertEqual(list(self.out.iterdir()), [])

    # --- PBI-28: validation runs right after the download ---------------------
    def run_command(self, batch):
        urls = self.urls(batch)
        with self.assertLogs("spbuy.etl", "INFO") as logs, \
                contextlib.redirect_stdout(io.StringIO()):
            code = main(["--customers-url", urls["customers"], "--orders-url", urls["orders"],
                         "--labels-url", urls["labels"], "--out-dir", str(self.out)])
        folders = list(self.out.iterdir())
        self.assertEqual(len(folders), 1)
        return code, "\n".join(logs.output), folders[0]

    def test_valid_batch_is_validated_and_report_saved(self):
        code, text, folder = self.run_command("practice_valid")
        self.assertEqual(code, 0)
        self.assertIn("Validation PASS_WITH_FLAGS", text)
        self.assertTrue((folder / "validation_report.csv").is_file())

    def test_fatal_batch_stops_before_cleaning_and_rds(self):
        code, text, folder = self.run_command("practice_missing_column")
        self.assertEqual(code, 2)
        self.assertIn("Batch rejected by validation", text)
        self.assertIn("Stopped before cleaning, RDS and retraining", text)
        summary = json.loads((folder / "validation_summary.json").read_text(encoding="utf-8"))
        self.assertEqual(summary["status"], "fatal")


if __name__ == "__main__":
    unittest.main()

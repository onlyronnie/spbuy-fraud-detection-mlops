import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from scripts.render_shajesh_saved_results import (
    DEFAULT_FLOW_RUN_ID, DEFAULT_RECEIPT, DEFAULT_SOURCE, verify_source,
)


class SavedResultsTest(unittest.TestCase):
    def test_default_and_alternate_replay_with_checkout_line_endings(self):
        receipt = json.loads(DEFAULT_RECEIPT.read_text(encoding="utf-8"))
        with TemporaryDirectory() as directory:
            root = Path(directory)
            alternate = root / "sources"
            alternate.mkdir()
            for record in receipt["analyses"]:
                name = record["analysis"]
                source = DEFAULT_SOURCE / f"{name}.csv"
                raw = source.read_bytes().replace(b"\r\n", b"\n")
                copy = alternate / source.name
                for content in (raw, raw.replace(b"\n", b"\r\n")):
                    copy.write_bytes(content)
                    verify_source(copy, record["table_sha256"], name)
                copy.write_bytes(raw + b"changed\n")
                with self.assertRaisesRegex(ValueError, "checksum mismatch"):
                    verify_source(copy, record["table_sha256"], name)
                copy.write_bytes(raw)

            for label, options, run_id in (
                ("default", [], DEFAULT_FLOW_RUN_ID),
                ("alternate", ["--source-dir", str(alternate)], None),
            ):
                result = subprocess.check_output([
                    sys.executable, "-m", "scripts.render_shajesh_saved_results",
                    "--output-dir", str(root / label), *options,
                ], text=True)
                replay = json.loads(result)
                self.assertEqual(replay["source_flow_run_id"], run_id)
                self.assertFalse(replay["fresh_rds_query"])
                self.assertEqual(len(replay["source_table_sha256"]), 3)
                self.assertEqual(len(replay["receipt_table_sha256"]), 3)

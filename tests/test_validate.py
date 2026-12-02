"""PBI-28 tests: fatal checks, row rejections, flags, relationships and the report.

Expected counts come from tests/fixtures/batches/manifest.json (PBI-47).
"""

import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.data.clean import FatalBatchError, clean_batch, load_batch  # noqa: E402
from src.data.validate import (main, read_batch, require_valid, validate_batch,  # noqa: E402
                               validate_frames, write_report)

FIXTURES = ROOT / "tests" / "fixtures" / "batches"
PRACTICE = ["practice_valid", "practice_dirty", "practice_invalid_rows",
            "practice_unmatched", "practice_repeat"]


def affected(result, file, check):
    rows = [c for c in result.checks if c["file"] == file and c["check"] == check]
    assert len(rows) == 1, (file, check, rows)
    return rows[0]["affected"], rows[0]["status"]


class PracticeBatchTests(unittest.TestCase):
    def test_valid_batch_has_no_fatal_or_rejected_rows(self):
        result = validate_batch(FIXTURES, "practice_valid")
        self.assertEqual(result.status, "pass_with_flags")   # only raw casing to tidy
        self.assertFalse(result.fatal)
        self.assertIsNone(result.stop_reason)
        self.assertFalse([c for c in result.checks if c["status"] in ("fatal", "reject_rows")])
        require_valid(result)

    def test_missing_column_batch_is_fatal_and_named(self):
        result = validate_batch(FIXTURES, "practice_missing_column")
        self.assertEqual(result.status, "fatal")
        self.assertIn("orders: missing required columns ['payment_method']", result.stop_reason)
        self.assertIn("labels: missing required columns ['is_fraud']", result.stop_reason)
        with self.assertRaisesRegex(FatalBatchError, "rejected by validation"):
            require_valid(result)

    def test_dirty_batch_flags_every_repairable_issue(self):
        result = validate_batch(FIXTURES, "practice_dirty")
        expected = {("customers", "country_code.format"): 6, ("labels", "country_code.format"): 4,
                    ("customers", "mobile_verified.variant"): 6,
                    ("customers", "mobile_verified.unrecognised"): 2,
                    ("customers", "first_order_datetime.missing"): 3,
                    ("orders", "collect_type.unknown"): 2, ("orders", "payment_method.missing"): 6,
                    ("orders", "num_items_ordered.missing"): 1,
                    ("orders", "order_date.other_format"): 10}
        for (file, check), count in expected.items():
            with self.subTest(check=check):
                self.assertEqual(affected(result, file, check), (count, "flag"))
        self.assertEqual(result.status, "pass_with_flags")

    def test_invalid_rows_batch_rejects_rows_not_the_batch(self):
        result = validate_batch(FIXTURES, "practice_invalid_rows")
        self.assertFalse(result.fatal)
        expected = {("customers", "key.blank"): (1, "reject_rows"),
                    ("orders", "key.blank"): (2, "reject_rows"),
                    ("labels", "labels.invalid_is_fraud"): (3, "reject_rows"),
                    ("labels", "labels.blank_customer_id"): (1, "reject_rows"),
                    ("labels", "key.conflicting_duplicate"): (2, "reject_rows"),
                    ("orders", "order_value.invalid_number"): (1, "flag"),
                    ("orders", "refund_value.negative"): (1, "flag"),
                    ("orders", "order_date.invalid"): (1, "flag")}
        for (file, check), want in expected.items():
            with self.subTest(check=check):
                self.assertEqual(affected(result, file, check), want)

    def test_unmatched_batch_reports_orphans_on_composite_keys(self):
        result = validate_batch(FIXTURES, "practice_unmatched")
        self.assertEqual(affected(result, "orders", "join.orders_without_labels"), (6, "flag"))
        self.assertEqual(affected(result, "labels", "join.labels_without_orders"), (5, "flag"))
        self.assertEqual(affected(result, "labels", "join.labels_without_customers"), (4, "flag"))
        for file, check in [("orders", "join.orders_without_labels.other_country"),
                            ("labels", "join.labels_without_orders.other_country"),
                            ("labels", "join.labels_without_customers.other_country")]:
            self.assertEqual(affected(result, file, check), (1, "flag"))

    def test_repeat_batch_flags_exact_duplicates(self):
        result = validate_batch(FIXTURES, "practice_repeat")
        self.assertEqual(affected(result, "orders", "key.exact_duplicate"), (2, "flag"))

    def test_counts_agree_with_the_pbi04_cleaner(self):
        rules = {"key.blank": "key.blank", "labels.blank_customer_id": "labels.blank_customer_id",
                 "labels.invalid_is_fraud": "labels.invalid_is_fraud",
                 "key.conflicting_duplicate": "key.conflicting_duplicate",
                 "key.exact_duplicate": "key.exact_duplicate",
                 "join.orders_without_labels": "joins.orders_without_labels",
                 "join.labels_without_orders": "joins.labels_without_orders",
                 "join.labels_without_customers": "joins.labels_without_customers"}
        for suffix in PRACTICE:
            result = validate_batch(FIXTURES, suffix)
            log = clean_batch(load_batch(FIXTURES, suffix)).log
            for check, rule in rules.items():
                for file in ["customers", "orders", "labels"]:
                    mine = sum(c["affected"] for c in result.checks
                               if c["file"] == file and c["check"] == check)
                    theirs = int(log[(log.file == file) & (log.rule == rule)].rows.sum())
                    with self.subTest(batch=suffix, file=file, check=check):
                        self.assertEqual(mine, theirs)


class DuplicateAfterCleaningTests(unittest.TestCase):
    """Duplicates are compared after PBI-04 cleaning, like clean_batch() (review on #338)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        for name in ["customers", "labels"]:
            shutil.copy(FIXTURES / f"{name}_practice_valid.csv", self.dir / f"{name}_t.csv")
        self.orders = (FIXTURES / "orders_practice_valid.csv").read_text(encoding="utf-8").splitlines()

    def tearDown(self):
        self.tmp.cleanup()

    def repeat_first_order(self, change):
        """Write orders with the first data row repeated after change(row) is applied."""
        header, first = self.orders[0].split(","), self.orders[1].split(",")
        copy = dict(zip(header, first))
        change(copy)
        lines = self.orders + [",".join(copy[c] for c in header)]
        (self.dir / "orders_t.csv").write_text("\n".join(lines) + "\n", encoding="utf-8")
        return validate_batch(self.dir, "t"), clean_batch(load_batch(self.dir, "t"))

    def assert_agrees(self, result, cleaned):
        log = cleaned.log
        for check in ["key.conflicting_duplicate", "key.exact_duplicate"]:
            theirs = int(log[(log.file == "orders") & (log.rule == check)].rows.sum())
            self.assertEqual(affected(result, "orders", check)[0], theirs, check)

    def test_casing_only_copy_is_an_exact_duplicate_not_a_conflict(self):
        def upper(row):
            row["collect_type"] = row["collect_type"].upper()
            row["payment_method"] = " " + row["payment_method"].upper() + " "
        result, cleaned = self.repeat_first_order(upper)
        self.assertEqual(affected(result, "orders", "key.conflicting_duplicate"), (0, "pass"))
        self.assertEqual(affected(result, "orders", "key.exact_duplicate"), (1, "flag"))
        self.assertEqual(affected(result, "labels", "join.labels_without_orders"), (0, "pass"))
        self.assertEqual(len(cleaned.orders), len(self.orders) - 1)
        self.assert_agrees(result, cleaned)

    def test_different_value_is_still_a_conflict(self):
        def change_value(row):
            row["order_value"] = str(float(row["order_value"]) + 1)
        result, cleaned = self.repeat_first_order(change_value)
        self.assertEqual(affected(result, "orders", "key.conflicting_duplicate"), (2, "reject_rows"))
        self.assertEqual(affected(result, "orders", "key.exact_duplicate"), (0, "pass"))
        self.assert_agrees(result, cleaned)

    def test_validation_does_not_change_the_raw_frames(self):
        self.repeat_first_order(lambda row: row.update(collect_type=row["collect_type"].upper()))
        frames, _ = read_batch(self.dir, "t")
        before = {name: frame.copy() for name, frame in frames.items()}
        validate_frames(frames, "t")
        for name, frame in frames.items():
            pd.testing.assert_frame_equal(frame, before[name], obj=name)


class FatalCaseTests(unittest.TestCase):
    """One test per batch-level rejection reason, on copies of practice_valid."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        for name in ["customers", "orders", "labels"]:
            shutil.copy(FIXTURES / f"{name}_practice_valid.csv", self.dir / f"{name}_t.csv")

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, name, content):
        mode = "wb" if isinstance(content, bytes) else "w"
        with open(self.dir / f"{name}_t.csv", mode, **({} if mode == "wb" else {"encoding": "utf-8"})) as f:
            f.write(content)

    def assert_fatal(self, file, check, text):
        result = validate_batch(self.dir, "t")
        self.assertTrue(result.fatal, result.table())
        self.assertEqual(affected(result, file, check)[1], "fatal")
        self.assertIn(text, result.stop_reason)
        self.assertTrue(result.stop_reason.startswith(file) or f"; {file}:" in result.stop_reason)

    def test_unchanged_copy_is_not_fatal(self):
        self.assertFalse(validate_batch(self.dir, "t").fatal)

    def test_missing_file(self):
        (self.dir / "labels_t.csv").unlink()
        self.assert_fatal("labels", "file.missing", "file missing: labels_t.csv")

    def test_empty_file(self):
        self.write("orders", "")
        self.assert_fatal("orders", "file.empty", "file is empty")

    def test_unreadable_file(self):
        self.write("customers", bytes(range(128, 256)) * 50)
        self.assert_fatal("customers", "file.unreadable", "not a readable CSV")

    def test_header_only(self):
        self.write("labels", "country_code,order_id,customer_id,is_fraud\n")
        self.assert_fatal("labels", "file.no_rows", "header but no data rows")

    def test_missing_required_column(self):
        self.write("customers", "country_code,customer_id\nMY,abc\n")
        self.assert_fatal("customers", "schema.missing_columns", "mobile_verified")

    def test_duplicate_column_names(self):
        self.write("labels", "country_code,order_id,customer_id,is_fraud,is_fraud\nMY,a,b,0,1\n")
        self.assert_fatal("labels", "schema.duplicate_columns", "repeated")

    def test_duplicate_unknown_headers_are_not_reported_verbatim(self):
        self.write("labels", "country_code,order_id,customer_id,is_fraud,private-row,private-row\n"
                             "MY,a,b,0,x,y\n")
        result = validate_batch(self.dir, "t")
        self.assertTrue(result.fatal)
        self.assertIn("column names repeated", result.stop_reason)
        self.assertNotIn("private-row", result.stop_reason)
        self.assertNotIn("private-row", result.table().to_string())

    def test_no_usable_keys(self):
        self.write("orders", "country_code,order_id,collect_type,payment_method,order_value,"
                             "num_items_ordered,refund_value,order_date\n"
                             ",,delivery,cash,10,1,0,2023/06/01\nMY, ,pickup,cash,5,1,0,2023/06/01\n")
        self.assert_fatal("orders", "rows.none_usable", "no row has a usable composite key")

    def test_no_valid_fraud_labels(self):
        self.write("labels", "country_code,order_id,customer_id,is_fraud\nMY,a,b,yes\nMY,c,d,\n")
        self.assert_fatal("labels", "rows.none_usable", "is_fraud 0/1")


class ReportTests(unittest.TestCase):
    def test_report_files_and_exit_codes(self):
        with tempfile.TemporaryDirectory() as tmp:
            for suffix, code, status in [("practice_valid", 0, "pass_with_flags"),
                                         ("practice_missing_column", 2, "fatal")]:
                out = Path(tmp) / suffix
                self.assertEqual(main(["--data-dir", str(FIXTURES), "--suffix", suffix,
                                       "--out", str(out)]), code)
                summary = json.loads((out / "validation_summary.json").read_text(encoding="utf-8"))
                self.assertEqual(summary["status"], status)
                report = (out / "validation_report.csv").read_text(encoding="utf-8")
                self.assertTrue(report.startswith("file,check,status,affected,detail"))
                if status == "fatal":
                    self.assertIn("payment_method", summary["stop_reason"])
                    self.assertEqual(report.splitlines()[1].split(",")[2], "fatal")  # fatal first
                else:
                    self.assertIsNone(summary["stop_reason"])

    def test_write_report_creates_folder(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = write_report(validate_batch(FIXTURES, "practice_repeat"), Path(tmp) / "a" / "b")
            self.assertTrue((out / "validation_report.csv").is_file())


if __name__ == "__main__":
    unittest.main()

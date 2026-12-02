"""PBI-29: clean incoming practice batches (PBI-47) with the PBI-04 functions, through validation.

Expected numbers come from tests/fixtures/batches/manifest.json where it states them.
No RDS or network needed.
"""
import json
import shutil
import tempfile
import unittest
from pathlib import Path

import pandas as pd

from src.data.clean import FatalBatchError, clean_batch, load_batch
from src.etl.clean_incoming import ReconciliationError, clean_incoming, reconcile

BATCHES = Path(__file__).resolve().parent / "fixtures" / "batches"
MANIFEST = json.loads((BATCHES / "manifest.json").read_text())["batches"]
FILES = ["customers", "orders", "labels"]


def run(batch_id, out_dir=None):
    return clean_incoming(BATCHES, batch_id, out_dir)


def by_file(counts):
    return counts.set_index("file")


def rule_rows(why, file, rule):
    match = why[why["file"].eq(file) & why["rule"].eq(rule)]
    return int(match["rows"].sum())


class CountsAddUpTests(unittest.TestCase):
    def test_every_practice_batch_reconciles_to_its_input_rows(self):
        for batch in ["practice_valid", "practice_dirty", "practice_invalid_rows",
                      "practice_unmatched", "practice_repeat"]:
            with self.subTest(batch=batch):
                _, counts, _ = run(batch)
                for row in counts.itertuples():
                    self.assertEqual(row.input, row.rejected + row.dropped + row.retained)
                    self.assertEqual(row.retained, row.corrected + row.unchanged)
                self.assertEqual(by_file(counts)["input"].to_dict(), MANIFEST[batch]["rows"])

    def test_rejected_and_dropped_match_the_manifest(self):
        for batch in ["practice_valid", "practice_dirty", "practice_invalid_rows", "practice_repeat"]:
            with self.subTest(batch=batch):
                _, counts, _ = run(batch)
                expected = MANIFEST[batch]["expected_cleaner"]
                self.assertEqual(by_file(counts)["rejected"].to_dict(), expected["rejected"])
                self.assertEqual(by_file(counts)["dropped"].to_dict(), expected["dropped"])

    def test_broken_counts_stop_the_batch(self):
        frames = load_batch(BATCHES, "practice_valid")
        result = clean_batch(frames)
        result.orders = result.orders.iloc[1:]          # a row vanishes without a reason
        with self.assertRaises(ReconciliationError) as caught:
            reconcile(frames, result, "practice_valid")
        self.assertIn("orders: input 200", str(caught.exception))


class CleanAndDirtyTests(unittest.TestCase):
    def test_dirty_batch_corrections_match_the_planted_problems(self):
        planted = MANIFEST["practice_dirty"]["planted"]
        _, counts, why = run("practice_dirty")
        self.assertEqual(rule_rows(why, "customers", "country_code.trim_upper"),
                         planted["customers_country_variant"])
        self.assertEqual(rule_rows(why, "customers", "mobile_verified.map"), planted["mobile_mapped"])
        self.assertEqual(rule_rows(why, "customers", "mobile_verified.unrecognised"),
                         planted["mobile_unrecognised"])
        self.assertEqual(rule_rows(why, "orders", "payment_method.missing"),
                         planted["payment_method_missing"])
        self.assertEqual(rule_rows(why, "orders", "collect_type.unknown"), planted["collect_type_unknown"])
        self.assertEqual(rule_rows(why, "labels", "country_code.trim_upper"),
                         planted["labels_country_variant"])
        # 6 country + 6 mobile mapped + 2 unrecognised customers, all different rows
        self.assertEqual(by_file(counts).loc["customers", "corrected"], 14)
        self.assertEqual(by_file(counts).loc["labels", "corrected"], 4)

    def test_valid_batch_only_normalises_casing(self):
        """practice_valid uses the base data's capitalised categories ("Delivery"), so the only
        changes are the approved trim + lower-case rules; nothing rejected, dropped or set missing."""
        _, counts, why = run("practice_valid")
        changed = set(why.loc[why["action"].eq("changed"), "rule"])
        self.assertTrue(changed <= {"collect_type.trim_lower", "payment_method.trim_lower"}, changed)
        self.assertEqual(by_file(counts).loc["customers", "corrected"], 0)
        self.assertEqual(by_file(counts).loc["labels", "corrected"], 0)

    def test_already_clean_batch_comes_through_unchanged(self):
        """Cleaning the cleaned output again changes nothing: no corrections, rejections or drops."""
        result, _, _ = run("practice_dirty")
        with tempfile.TemporaryDirectory() as tmp:
            for name in FILES:
                getattr(result, name).to_csv(Path(tmp) / f"{name}_again.csv", index=False)
            _, counts, _ = clean_incoming(tmp, "again")
        self.assertEqual(counts["corrected"].sum(), 0, counts)
        self.assertEqual(counts["rejected"].sum() + counts["dropped"].sum(), 0)


class StopAndLogTests(unittest.TestCase):
    def test_unrecoverable_batch_stops_with_a_clear_message(self):
        with self.assertRaises(FatalBatchError) as caught:
            run("practice_missing_column")
        message = str(caught.exception)
        self.assertIn("practice_missing_column", message)
        self.assertIn("payment_method", message)
        self.assertIn("is_fraud", message)

    def test_missing_file_stops_before_cleaning(self):
        with tempfile.TemporaryDirectory() as tmp:
            for name in ["customers", "orders"]:
                shutil.copy(BATCHES / f"{name}_practice_valid.csv", Path(tmp) / f"{name}_partial.csv")
            with self.assertRaises(FatalBatchError):
                clean_incoming(tmp, "partial")

    def test_batch_log_files_carry_the_batch_id(self):
        with tempfile.TemporaryDirectory() as tmp:
            _, counts, why = run("practice_invalid_rows", out_dir=tmp)
            folder = Path(tmp) / "practice_invalid_rows"
            self.assertEqual(sorted(p.name for p in folder.iterdir()),
                             ["clean_counts.csv", "clean_reasons.csv", "rejected.csv"])
            for name in ["clean_counts.csv", "clean_reasons.csv", "rejected.csv"]:
                saved = pd.read_csv(folder / name)
                self.assertTrue(saved["batch_id"].eq("practice_invalid_rows").all(), name)
            self.assertEqual(len(pd.read_csv(folder / "rejected.csv")), counts["rejected"].sum())
        self.assertTrue(why["reason"].notna().all())


if __name__ == "__main__":
    unittest.main()

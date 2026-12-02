"""PBI-04-T03: run the unchanged cleaner on every PBI-47 practice batch.

Expected values come from tests/fixtures/batches/manifest.json, written by the
batch generator, so the cleaner is checked against an independent record.
"""

import json
from pathlib import Path
import unittest

from src.data.clean import FatalBatchError, clean_batch, load_batch

BATCHES = Path(__file__).resolve().parent / "fixtures" / "batches"
MANIFEST = json.loads((BATCHES / "manifest.json").read_text())["batches"]
FLAG_TABLE = {"flag_mobile_unrecognised": "customers"}


def logged(result, file, rule):
    rows = result.log[result.log["file"].eq(file) & result.log["rule"].eq(rule)]
    return int(rows["rows"].sum())


class PracticeBatchTests(unittest.TestCase):
    def cleaned(self, suffix):
        return clean_batch(load_batch(BATCHES, suffix))

    def test_every_batch_matches_its_manifest(self):
        for suffix, info in MANIFEST.items():
            expected = info["expected_cleaner"]
            if not isinstance(expected, dict):
                continue
            with self.subTest(batch=suffix):
                result = self.cleaned(suffix)
                summary = result.summary().set_index("file")
                for name, rows in info["rows"].items():
                    self.assertEqual(summary.loc[name, "input_rows"], rows)
                    self.assertEqual(summary.loc[name, "rejected_rows"], expected["rejected"][name])
                    self.assertEqual(summary.loc[name, "dropped_rows"], expected["dropped"][name])
                for flag, count in expected.get("flags", {}).items():
                    table = getattr(result, FLAG_TABLE.get(flag, "orders"))
                    self.assertEqual(int(table[flag].sum()), count, flag)
                for name, count in expected.get("country_code_changed", {}).items():
                    self.assertEqual(logged(result, name, "country_code.trim_upper"), count)
                if "mobile_verified_mapped" in expected:
                    self.assertEqual(logged(result, "customers", "mobile_verified.map"),
                                     expected["mobile_verified_mapped"])
                if "payment_method_missing_to_unknown" in expected:
                    self.assertEqual(logged(result, "orders", "payment_method.missing"),
                                     expected["payment_method_missing_to_unknown"])
                missing = expected.get("missing_kept", {})
                if "first_order_datetime" in missing:
                    self.assertEqual(logged(result, "customers", "first_order_datetime.missing"),
                                     missing["first_order_datetime"])
                if "num_items_ordered" in missing:
                    self.assertEqual(logged(result, "orders", "num_items_ordered.missing"),
                                     missing["num_items_ordered"])

    def test_labels_are_never_invented(self):
        for suffix, info in MANIFEST.items():
            if not isinstance(info["expected_cleaner"], dict):
                continue
            with self.subTest(batch=suffix):
                result = self.cleaned(suffix)
                self.assertTrue(result.labels["is_fraud"].isin([0, 1]).all())
                self.assertLessEqual(len(result.labels), info["rows"]["labels"])

    def test_schema_failure_stops_the_whole_batch(self):
        with self.assertRaises(FatalBatchError) as caught:
            self.cleaned("practice_missing_column")
        self.assertIn("payment_method", str(caught.exception))
        self.assertIn("is_fraud", str(caught.exception))

    def test_unmatched_batch_orphans_match_the_manifest(self):
        expected = MANIFEST["practice_unmatched"]["expected_joins"]
        result = self.cleaned("practice_unmatched")
        self.assertEqual(logged(result, "orders", "joins.orders_without_labels"),
                         expected["orders_without_labels"])
        self.assertEqual(logged(result, "labels", "joins.labels_without_orders"),
                         expected["labels_without_orders"])
        self.assertEqual(logged(result, "labels", "joins.labels_without_customers"),
                         expected["labels_without_customers"])
        self.assertEqual(logged(result, "labels", "joins.labels_without_orders.country_mismatch"), 1)
        self.assertEqual(len(result.orders), MANIFEST["practice_unmatched"]["rows"]["orders"])


if __name__ == "__main__":
    unittest.main()

"""Synthetic tests of the readback checker, not evidence of actual RDS state."""
import unittest
from io import StringIO
from copy import deepcopy
from pathlib import Path
import pandas as pd

from src.data.clean import load_batch, clean_batch
from src.data.join import join_labelled_orders
from src.ml.verification import verify_features, reconcile_readback


class VerificationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cleaned = clean_batch(load_batch(Path(__file__).parent / "fixtures/batches", "practice_dirty"))
        cls.joined = join_labelled_orders(cleaned.customers, cleaned.orders, cleaned.labels).data

    def readback(self):
        frame = self.joined.copy(deep=True)
        frame["order_batch_id"] = "base"
        frame["snapshot_batch_id"] = "base"
        return frame

    def test_features_and_reordered_export_preserve_business_values(self):
        before = deepcopy(self.joined)
        self.assertEqual(verify_features(self.joined)["rows"], 200)
        self.assertEqual(reconcile_readback(self.joined, self.readback().iloc[::-1], "base")["rows"], 200)
        pd.testing.assert_frame_equal(self.joined, before)

    def test_changed_values_and_null_patterns_fail(self):
        for column, value in [("order_value", 99999), ("payment_method", "replaced"),
                              ("num_items_ordered", None), ("order_date", pd.Timestamp("2000-01-01"))]:
            with self.subTest(column=column):
                frame = self.readback()
                frame.loc[0, column] = value
                with self.assertRaises(AssertionError):
                    reconcile_readback(self.joined, frame, "base")

    def test_missing_rows_duplicates_and_snapshot_changes_fail(self):
        frames = [self.readback().iloc[1:],
                  pd.concat([self.readback(), self.readback().iloc[:1]])]
        frame = self.readback(); frame.loc[0, "snapshot_batch_id"] = "later"
        frames.append(frame)
        for frame in frames:
            with self.assertRaises((ValueError, AssertionError)):
                reconcile_readback(self.joined, frame, "base")

    def test_missing_columns_or_batch_id_fail(self):
        with self.assertRaises(ValueError):
            reconcile_readback(self.joined, self.readback().drop(columns="refund_value"), "base")
        with self.assertRaises(ValueError):
            reconcile_readback(self.joined, self.readback(), "")

    def test_csv_readback_types_and_missing_values_match(self):
        exported = pd.read_csv(StringIO(self.readback().to_csv(index=False)),
                               dtype="string", keep_default_na=False, na_values=[""])
        self.assertEqual(reconcile_readback(self.joined, exported, "base")["rows"], 200)

    def test_nullable_mysql_boolean_readback_uses_numeric_tokens(self):
        # A nullable MySQL BOOLEAN/TINYINT can arrive via pandas as float64,
        # then as '1.0'/'0.0' in a CSV. These are valid business booleans.
        exported = self.readback()
        exported["mobile_verified"] = exported.mobile_verified.astype("Float64")
        exported = pd.read_csv(StringIO(exported.to_csv(index=False)),
                               dtype="string", keep_default_na=False, na_values=[""])
        self.assertEqual(reconcile_readback(self.joined, exported, "base")["rows"], 200)

    def test_non_boolean_snapshot_value_is_rejected(self):
        for token in ["2", "yes", "-1"]:
            with self.subTest(token=token):
                exported = self.readback()
                exported["mobile_verified"] = exported.mobile_verified.astype(object)
                exported.loc[0, "mobile_verified"] = token
                with self.assertRaises(AssertionError):
                    reconcile_readback(self.joined, exported, "base")


if __name__ == "__main__":
    unittest.main()

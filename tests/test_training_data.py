"""PBI-32: offline tests for the training-data checks and dataset_version (no RDS needed)."""
import hashlib
import unittest
from unittest import mock

import pandas as pd

from src.db.training_data import (DATASET_SQL, EXCLUDED_HISTORY_COLUMNS, KEY_COLUMNS, OUTPUT_COLUMNS, DatasetError,
                                  check_dataset, dataset_version, load_training_data)


def sample():
    """Three valid labelled orders from two batches; same order_id in two countries is allowed."""
    return pd.DataFrame({
        "country_code": ["MY", "MY", "PH"],
        "order_id": ["o1", "o2", "o1"],
        "customer_id": ["c1", "c2", "c3"],
        "order_batch_id": ["base", "base", "batch2"],
        "snapshot_batch_id": ["base", "base", "batch2"],
        "payment_method": ["credit card", "balance", "unknown"],
        "collect_type": ["delivery", "pickup", "delivery"],
        "order_value": [12.5, 3.0, 60.0],
        "num_items_ordered": [1.0, 2.0, None],
        "order_date": pd.to_datetime(["2026-01-01", "2026-01-02", "2026-02-01"]),
        "is_fraud": [0, 1, 0],
    })


class CheckDatasetTests(unittest.TestCase):
    def test_valid_dataset_returns_counts_per_batch(self):
        report = check_dataset(sample())
        self.assertEqual(report["rows"], 3)
        self.assertEqual(report["fraud"], 1)
        self.assertEqual(report["batches"], {"base": {"rows": 2, "fraud": 1},
                                             "batch2": {"rows": 1, "fraud": 0}})

    def test_output_never_includes_excluded_history_fields(self):
        self.assertFalse(set(EXCLUDED_HISTORY_COLUMNS) & set(OUTPUT_COLUMNS))

    def assert_rejected(self, frame, message):
        with self.assertRaises(DatasetError) as caught:
            check_dataset(frame)
        self.assertIn(message, str(caught.exception))

    def test_duplicate_key_is_rejected(self):
        df = sample()
        self.assert_rejected(pd.concat([df, df.iloc[[0]]]), "duplicate")

    def test_missing_key_is_rejected(self):
        df = sample()
        df.loc[0, "order_id"] = None
        self.assert_rejected(df, "missing key")

    def test_null_label_is_rejected(self):
        df = sample().astype({"is_fraud": float})      # MySQL NULL arrives as NaN in a float column
        df.loc[0, "is_fraud"] = None
        self.assert_rejected(df, "not 0/1")

    def test_label_other_than_0_or_1_is_rejected(self):
        df = sample()
        df.loc[0, "is_fraud"] = 2
        self.assert_rejected(df, "not 0/1")

    def test_missing_batch_or_snapshot_is_rejected(self):
        df = sample()
        df.loc[0, "order_batch_id"] = None
        df.loc[1, "snapshot_batch_id"] = None
        self.assert_rejected(df, "without order_batch_id")
        self.assert_rejected(df, "without a customer snapshot")

    def test_excluded_history_field_is_rejected(self):
        self.assert_rejected(sample().assign(refund_value=0.0), "excluded history columns")

    def test_missing_column_is_rejected(self):
        self.assert_rejected(sample().drop(columns=["order_date"]), "missing columns")

    def test_empty_dataset_is_rejected(self):
        self.assert_rejected(sample().iloc[0:0], "no labelled orders")


class LoadTrainingDataTests(unittest.TestCase):
    def test_profiled_native_fetch_preserves_typed_rows_without_sqlalchemy_row_wrappers(self):
        expected = sample()
        engine = mock.MagicMock()
        connection = engine.connect.return_value.__enter__.return_value
        connection.dialect.driver = 'mysqlconnector'
        raw = connection.connection.driver_connection
        cursor = raw.cursor.return_value.__enter__.return_value
        cursor.column_names = OUTPUT_COLUMNS
        cursor.fetchall.return_value = list(expected.itertuples(index=False, name=None))
        phases = {}
        frame, version, counts = load_training_data(engine, phases=phases)
        pd.testing.assert_frame_equal(frame, expected)
        self.assertEqual(version, dataset_version(expected))
        self.assertEqual(counts['rows'], len(expected))
        cursor.execute.assert_called_once_with(str(DATASET_SQL))
        connection.execute.assert_not_called()
        self.assertIn('buffered_execute_and_transfer', phases)
        self.assertIn('fingerprint', phases)

    def test_null_label_from_rds_gives_dataset_error_not_a_crash(self):
        df = sample().astype({"is_fraud": float})
        df.loc[0, "is_fraud"] = None
        with mock.patch("src.db.training_data.fetch_labelled_orders", return_value=df):
            with self.assertRaises(DatasetError):
                load_training_data(engine=object())

    def test_valid_rows_come_back_with_integer_labels_and_a_version(self):
        df = sample().astype({"is_fraud": float})      # float labels, as pd.read_sql can return them
        with mock.patch("src.db.training_data.fetch_labelled_orders", return_value=df):
            data, version, report = load_training_data(engine=object())
        self.assertEqual(data["is_fraud"].dtype.kind, "i")
        self.assertEqual(version, dataset_version(sample()))
        self.assertEqual(report["fraud"], 1)


class DatasetVersionTests(unittest.TestCase):
    def test_key_ordered_digest_matches_legacy_with_nulls_and_duplicate_index(self):
        frame = sample().iloc[::-1]
        frame.index = [5, 1, 5]
        expected = frame[OUTPUT_COLUMNS].sort_values(KEY_COLUMNS).reset_index(drop=True)
        hashes = pd.util.hash_pandas_object(expected, index=False).to_numpy()
        digest = hashlib.sha256(hashes.tobytes()).hexdigest()[:12]
        self.assertEqual(dataset_version(frame), f"base+batch2_n3_{digest}")

    def test_same_data_gives_same_version_whatever_the_row_order(self):
        df = sample()
        self.assertEqual(dataset_version(df), dataset_version(df.iloc[::-1]))

    def test_any_changed_value_changes_the_version(self):
        changed = sample()
        changed.loc[0, "order_value"] = 99.0
        self.assertNotEqual(dataset_version(sample()), dataset_version(changed))

    def test_version_names_batches_and_row_count(self):
        self.assertTrue(dataset_version(sample()).startswith("base+batch2_n3_"))


if __name__ == "__main__":
    unittest.main()

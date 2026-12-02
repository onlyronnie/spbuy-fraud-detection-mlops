"""PBI-05-T02: join tests for unmatched keys, duplicates, labels and row counts."""

import json
from pathlib import Path
import unittest

import pandas as pd
from pandas.testing import assert_frame_equal

from src.data.clean import clean_batch, load_batch
from src.data.join import JoinError, join_labelled_orders

BATCHES = Path(__file__).resolve().parent / "fixtures" / "batches"
MANIFEST = json.loads((BATCHES / "manifest.json").read_text())["batches"]


def frames():
    customers = pd.DataFrame({"country_code": ["MY", "MY", "PH"],
                              "customer_id": ["c1", "c2", "c1"],
                              "mobile_verified": [True, False, True],
                              "flag_invalid_number": [False, False, True]})
    orders = pd.DataFrame({"country_code": ["MY", "MY", "MY", "PH"],
                           "order_id": ["o1", "o2", "o3", "o1"],
                           "order_value": [10.0, 20.0, 30.0, 40.0],
                           "flag_invalid_number": [False, True, False, False]})
    labels = pd.DataFrame({"country_code": ["MY", "MY", "MY", "PH"],
                           "order_id": ["o1", "o2", "o3", "o1"],
                           "customer_id": ["c1", "c1", "c2", "c1"],
                           "is_fraud": [0, 1, 0, 1]})
    return customers, orders, labels


class JoinTests(unittest.TestCase):
    def test_joins_on_composite_keys_one_row_per_order(self):
        result = join_labelled_orders(*frames())
        self.assertEqual(len(result.data), 4)
        self.assertFalse(result.data.duplicated(["country_code", "order_id"]).any())
        # Same order_id in two countries stays two separate orders.
        ph = result.data[result.data.country_code.eq("PH")]
        self.assertEqual(ph.order_value.tolist(), [40.0])
        self.assertEqual(ph.is_fraud.tolist(), [1])

    def test_customer_with_many_orders_is_not_duplicated(self):
        result = join_labelled_orders(*frames())
        self.assertEqual((result.data.customer_id.eq("c1") & result.data.country_code.eq("MY")).sum(), 2)

    def test_shared_flag_columns_are_kept_separately(self):
        data = join_labelled_orders(*frames()).data
        self.assertIn("flag_invalid_number", data)
        self.assertIn("customer_flag_invalid_number", data)

    def test_unmatched_rows_are_excluded_and_reported(self):
        customers, orders, labels = frames()
        orders = pd.concat([orders, pd.DataFrame({"country_code": ["MY"], "order_id": ["o9"],
                                                  "order_value": [1.0], "flag_invalid_number": [False]})])
        labels = pd.concat([labels, pd.DataFrame({"country_code": ["MY"], "order_id": ["o8"],
                                                  "customer_id": ["c1"], "is_fraud": [0]})])
        customers = customers[customers.customer_id.ne("c2")]     # o3's customer missing
        result = join_labelled_orders(customers, orders, labels)
        report = dict(zip(result.report.check, result.report.rows))
        self.assertEqual(report["orders_without_labels"], 1)
        self.assertEqual(report["labels_without_orders"], 1)
        self.assertEqual(report["labels_without_customers"], 1)
        self.assertEqual(report["labelled_orders_without_customer"], 1)
        self.assertEqual(report["labelled_orders_out"], 3)
        self.assertNotIn("o9", result.data.order_id.tolist())
        self.assertNotIn("o3", result.data.order_id.tolist())

    def test_country_mismatch_is_not_matched_by_id_alone(self):
        customers, orders, labels = frames()
        labels.loc[2, "country_code"] = "PH"          # o3 labelled under the wrong country
        result = join_labelled_orders(customers, orders, labels)
        self.assertNotIn("o3", result.data.order_id.tolist())
        report = dict(zip(result.report.check, result.report.rows))
        self.assertEqual(report["orders_without_labels"], 1)

    def test_duplicate_keys_stop_the_join(self):
        customers, orders, labels = frames()
        for name, frame in [("orders", orders), ("labels", labels), ("customers", customers)]:
            with self.subTest(file=name):
                args = {"customers": customers, "orders": orders, "labels": labels}
                args[name] = pd.concat([frame, frame.iloc[[0]]])
                with self.assertRaisesRegex(JoinError, name):
                    join_labelled_orders(**args)

    def test_invalid_labels_stop_the_join(self):
        customers, orders, labels = frames()
        labels.loc[0, "is_fraud"] = 2
        with self.assertRaisesRegex(JoinError, "is_fraud"):
            join_labelled_orders(customers, orders, labels)
        customers, orders, labels = frames()
        labels.loc[0, "customer_id"] = None
        with self.assertRaisesRegex(JoinError, "customer_id"):
            join_labelled_orders(customers, orders, labels)

    def test_inputs_are_not_changed(self):
        customers, orders, labels = frames()
        before = [f.copy(deep=True) for f in (customers, orders, labels)]
        join_labelled_orders(customers, orders, labels)
        for frame, copy in zip((customers, orders, labels), before):
            assert_frame_equal(frame, copy)


class PracticeBatchJoinTests(unittest.TestCase):
    def joined(self, suffix):
        cleaned = clean_batch(load_batch(BATCHES, suffix))
        return join_labelled_orders(cleaned.customers, cleaned.orders, cleaned.labels)

    def test_unmatched_batch_matches_manifest(self):
        expected = MANIFEST["practice_unmatched"]["expected_joins"]
        report = dict(zip(*self.joined("practice_unmatched").report.T.values))
        for check, rows in expected.items():
            self.assertEqual(report[check], rows, check)

    def test_valid_batch_keeps_every_order(self):
        report = dict(zip(*self.joined("practice_valid").report.T.values))
        self.assertEqual(report["labelled_orders_out"], report["orders_in"])

    def test_every_batch_has_one_row_per_order_and_binary_labels(self):
        for suffix in ["practice_valid", "practice_dirty", "practice_unmatched",
                       "practice_repeat", "practice_invalid_rows"]:
            with self.subTest(batch=suffix):
                data = self.joined(suffix).data
                self.assertFalse(data.duplicated(["country_code", "order_id"]).any())
                self.assertTrue(data.is_fraud.isin([0, 1]).all())


if __name__ == "__main__":
    unittest.main()

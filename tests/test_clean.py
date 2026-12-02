"""Synthetic clean and dirty cases for PBI-04; no original data is needed for these tests."""

from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import pandas as pd
from pandas.testing import assert_frame_equal

from src.data.clean import FLAGS, FatalBatchError, clean_batch, load_batch


def fixtures():
    customers = pd.DataFrame({
        "country_code": ["MY", "MY"], "customer_id": ["c1", "c2"],
        "mobile_verified": ["True", "False"], "num_orders_last_50days": ["2", "3"],
        "num_cancelled_orders_last_50days": ["0", "1"],
        "num_refund_orders_last_50days": ["0", "0"],
        "total_payment_last_50days": ["20", "30"], "num_associated_customers": ["1", "1"],
        "first_order_datetime": ["2024-01-10 15:00:00", "2024-02-01 10:00:00"],
    })
    orders = pd.DataFrame({
        "country_code": ["MY", "MY"], "order_id": ["o1", "o2"],
        "collect_type": ["delivery", "pickup"], "payment_method": ["credit card", "credit card"],
        "order_value": ["20", "30"], "num_items_ordered": ["1", "2"],
        "refund_value": ["0", "0"], "order_date": ["2024/01/10", "2024/02/03"],
    })
    labels = pd.DataFrame({"country_code": ["MY", "MY"], "order_id": ["o1", "o2"],
                           "customer_id": ["c1", "c2"], "is_fraud": ["0", "1"]})
    return {"customers": customers, "orders": orders, "labels": labels}


def logged(result, file, rule):
    """Row count the cleaning log recorded for one rule."""
    rows = result.log[result.log["file"].eq(file) & result.log["rule"].eq(rule)]
    return int(rows["rows"].sum())


def add_row(data, name, **changes):
    """Append a copy of the first row of one file with some values changed."""
    extra = data[name].iloc[[0]].copy()
    for column, value in changes.items():
        extra[column] = value
    data[name] = pd.concat([data[name], extra], ignore_index=True)


class CleanTests(unittest.TestCase):
    def test_clean_batch_keeps_every_row_and_does_not_mutate_inputs(self):
        data = fixtures()
        original = deepcopy(data)
        result = clean_batch(data)
        for name in data:
            assert_frame_equal(data[name], original[name])
        summary = result.summary().set_index("file")
        self.assertTrue(summary["input_rows"].eq(summary["retained_rows"]).all())
        self.assertTrue(summary[["rejected_rows", "dropped_rows"]].eq(0).all().all())
        self.assertTrue(result.rejected.empty)
        for name, flags in FLAGS.items():
            self.assertFalse(getattr(result, name)[flags].any().any())

    def test_text_variants_are_normalised_and_counted(self):
        data = fixtures()
        data["labels"].loc[0, "country_code"] = " my "
        data["orders"].loc[0, "collect_type"] = " Delivery "
        data["orders"].loc[1, "payment_method"] = "Credit Card"
        result = clean_batch(data)
        self.assertEqual(result.labels.loc[0, "country_code"], "MY")
        self.assertEqual(result.orders["collect_type"].tolist(), ["delivery", "pickup"])
        self.assertEqual(result.orders.loc[1, "payment_method"], "credit card")
        self.assertEqual(logged(result, "labels", "country_code.trim_upper"), 1)
        self.assertEqual(logged(result, "orders", "collect_type.trim_lower"), 1)
        self.assertEqual(logged(result, "orders", "payment_method.trim_lower"), 1)

    def test_missing_values_follow_register_without_imputation(self):
        data = fixtures()
        data["orders"].loc[0, "payment_method"] = ""
        data["orders"].loc[1, "num_items_ordered"] = " "
        data["customers"].loc[0, "first_order_datetime"] = ""
        result = clean_batch(data)
        self.assertEqual(result.orders.loc[0, "payment_method"], "unknown")
        self.assertTrue(pd.isna(result.orders.loc[1, "num_items_ordered"]))
        self.assertTrue(pd.isna(result.customers.loc[0, "first_order_datetime"]))
        self.assertEqual(logged(result, "orders", "payment_method.missing"), 1)
        self.assertEqual(logged(result, "orders", "num_items_ordered.missing"), 1)
        self.assertEqual(logged(result, "customers", "first_order_datetime.missing"), 1)
        self.assertEqual(len(result.orders), 2)

    def test_unknown_collect_type_is_set_unknown_and_flagged(self):
        data = fixtures()
        data["orders"].loc[0, "collect_type"] = "drone"
        result = clean_batch(data)
        self.assertEqual(result.orders.loc[0, "collect_type"], "unknown")
        self.assertEqual(result.orders["flag_collect_unknown"].tolist(), [True, False])
        self.assertEqual(logged(result, "orders", "collect_type.unknown"), 1)

    def test_mobile_tokens_map_and_unrecognised_values_are_not_guessed(self):
        data = fixtures()
        add_row(data, "customers", customer_id="c3")
        data["customers"]["mobile_verified"] = ["yes", " N ", "maybe"]
        result = clean_batch(data)
        mobile = result.customers["mobile_verified"]
        self.assertEqual(mobile.iloc[0], True)
        self.assertEqual(mobile.iloc[1], False)
        self.assertTrue(pd.isna(mobile.iloc[2]))
        self.assertEqual(result.customers["flag_mobile_unrecognised"].tolist(), [False, False, True])
        self.assertEqual(logged(result, "customers", "mobile_verified.unrecognised"), 1)

    def test_refund_above_order_value_is_kept_and_flagged(self):
        data = fixtures()
        data["orders"].loc[0, "refund_value"] = "25"
        result = clean_batch(data)
        self.assertEqual(len(result.orders), 2)
        self.assertEqual(result.orders.loc[0, "refund_value"], 25)
        self.assertEqual(result.orders["flag_refund_exceeds_order"].tolist(), [True, False])
        self.assertEqual(logged(result, "orders", "refund_value.exceeds_order_value"), 1)

    def test_three_approved_date_formats_parse_and_others_are_flagged(self):
        data = fixtures()
        add_row(data, "orders", order_id="o3")
        add_row(data, "orders", order_id="o4")
        data["orders"]["order_date"] = ["2024/01/10", "2024-01-10", "2024/Jan/10", "10/01/2024"]
        result = clean_batch(data)
        dates = result.orders["order_date"]
        self.assertTrue(dates.iloc[:3].eq(pd.Timestamp("2024-01-10")).all())
        self.assertTrue(pd.isna(dates.iloc[3]))
        self.assertEqual(result.orders["flag_invalid_order_date"].tolist(), [False, False, False, True])
        self.assertEqual(logged(result, "orders", "order_date.invalid"), 1)

    def test_invalid_and_negative_numbers_are_flagged_not_dropped(self):
        data = fixtures()
        data["orders"].loc[0, "order_value"] = "abc"
        data["orders"].loc[1, "refund_value"] = "-5"
        result = clean_batch(data)
        self.assertEqual(len(result.orders), 2)
        self.assertTrue(pd.isna(result.orders.loc[0, "order_value"]))
        self.assertEqual(result.orders.loc[1, "refund_value"], -5)
        self.assertEqual(result.orders["flag_invalid_number"].tolist(), [True, False])
        self.assertEqual(result.orders["flag_negative_number"].tolist(), [False, True])
        self.assertEqual(logged(result, "orders", "order_value.invalid_number"), 1)
        self.assertEqual(logged(result, "orders", "refund_value.negative"), 1)

    def test_formatting_only_duplicate_is_dropped_and_conflict_is_rejected(self):
        data = fixtures()
        add_row(data, "orders", collect_type=" Delivery", order_value="20.0",
                order_date="2024-01-10", country_code="my")
        add_row(data, "labels", is_fraud="1")
        result = clean_batch(data)
        self.assertEqual(result.orders["order_id"].tolist(), ["o1", "o2"])
        self.assertEqual(logged(result, "orders", "key.exact_duplicate"), 1)
        self.assertEqual(result.labels["order_id"].tolist(), ["o2"])
        self.assertEqual(logged(result, "labels", "key.conflicting_duplicate"), 2)
        rejected = result.rejected[result.rejected["file"].eq("labels")]
        self.assertEqual(rejected["csv_row"].tolist(), [2, 4])
        self.assertTrue(rejected["reason"].str.startswith("conflicting duplicate key").all())

    def test_invalid_labels_and_blank_keys_are_rejected_never_invented(self):
        data = fixtures()
        add_row(data, "labels", order_id="o3", is_fraud="")
        add_row(data, "labels", order_id="o4", is_fraud="unknown")
        add_row(data, "labels", order_id=" ")
        result = clean_batch(data)
        self.assertEqual(result.labels["is_fraud"].tolist(), [0, 1])
        self.assertTrue(result.labels["is_fraud"].isin([0, 1]).all())
        self.assertEqual(logged(result, "labels", "labels.invalid_is_fraud"), 2)
        self.assertEqual(logged(result, "labels", "key.blank"), 1)
        reasons = result.rejected.set_index("csv_row")["reason"]
        self.assertTrue(reasons.loc[4].startswith("is_fraud not 0/1"))
        self.assertTrue(reasons.loc[6].startswith("blank key"))

    def test_orphans_are_counted_with_composite_keys_and_kept(self):
        data = fixtures()
        add_row(data, "orders", order_id="o3")
        add_row(data, "labels", order_id="o4")
        add_row(data, "labels", order_id="o2", customer_id="c9", country_code="PH")
        result = clean_batch(data)
        self.assertEqual(len(result.orders), 3)
        self.assertEqual(len(result.labels), 4)
        self.assertEqual(logged(result, "orders", "joins.orders_without_labels"), 1)
        self.assertEqual(logged(result, "labels", "joins.labels_without_orders"), 2)
        self.assertEqual(logged(result, "labels", "joins.labels_without_orders.country_mismatch"), 1)
        self.assertEqual(logged(result, "labels", "joins.labels_without_customers"), 1)

    def test_order_before_customer_compares_calendar_days(self):
        data = fixtures()
        add_row(data, "orders", order_id="o3", order_date="2024/01/09")
        add_row(data, "labels", order_id="o3")
        result = clean_batch(data)
        self.assertEqual(result.orders["flag_order_before_customer"].tolist(), [False, False, True])
        self.assertEqual(len(result.orders), 3)
        self.assertEqual(logged(result, "orders", "joins.order_before_customer"), 1)

    def test_counts_add_up_for_a_dirty_batch(self):
        data = fixtures()
        add_row(data, "orders")
        add_row(data, "orders", order_id="")
        add_row(data, "labels", is_fraud="maybe", order_id="o9")
        summary = clean_batch(data).summary().set_index("file")
        total = summary["rejected_rows"] + summary["dropped_rows"] + summary["retained_rows"]
        self.assertTrue(total.eq(summary["input_rows"]).all())
        self.assertEqual(summary.loc["orders", "dropped_rows"], 1)
        self.assertEqual(summary.loc["orders", "rejected_rows"], 1)
        self.assertEqual(summary.loc["labels", "rejected_rows"], 1)

    def test_missing_column_stops_the_whole_batch(self):
        data = fixtures()
        data["orders"] = data["orders"].drop(columns="order_id")
        with self.assertRaisesRegex(FatalBatchError, "orders: missing columns.*order_id"):
            clean_batch(data)

    def test_loader_reads_any_suffix_and_fails_on_missing_file(self):
        with TemporaryDirectory(prefix="pbi04-test-") as folder:
            data = fixtures()
            data["orders"].loc[0, "payment_method"] = ""
            for name, frame in data.items():
                frame.to_csv(Path(folder) / f"{name}_practice.csv", index=False)
            loaded = load_batch(folder, "practice")
            self.assertEqual(loaded["orders"].loc[0, "payment_method"], "")
            self.assertEqual(clean_batch(loaded).orders.loc[0, "payment_method"], "unknown")
            (Path(folder) / "labels_practice.csv").unlink()
            with self.assertRaisesRegex(FatalBatchError, "missing file"):
                load_batch(folder, "practice")


if __name__ == "__main__":
    unittest.main()

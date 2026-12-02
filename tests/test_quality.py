"""Synthetic edge cases for PBI-02; no original data is needed for these tests."""

from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import pandas as pd
from pandas.testing import assert_frame_equal

from src.data.quality import FILES, analyse, load_inputs, parse_dates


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
        "collect_type": ["Delivery", "Delivery"], "payment_method": ["credit card", "credit card"],
        "order_value": ["20", "30"], "num_items_ordered": ["1.0", "2.0"],
        "refund_value": ["0", "0"], "order_date": ["2024/01/10", "2024/02/03"],
    })
    labels = pd.DataFrame({"country_code": ["MY", "MY"], "order_id": ["o1", "o2"],
                           "customer_id": ["c1", "c2"], "is_fraud": ["0", "1"]})
    return {"customers": customers, "orders": orders, "labels": labels}


def count(report, check_id):
    return int(report.checks.set_index("check_id").loc[check_id, "affected_rows"])


class QualityTests(unittest.TestCase):
    def test_analysis_does_not_mutate_inputs_or_claim_approvals(self):
        data = fixtures()
        data["orders"].loc[0, "payment_method"] = ""
        original = deepcopy(data)
        report = analyse(data)
        for name in data:
            assert_frame_equal(data[name], original[name])
        self.assertTrue(report.findings["decision_status"].eq("Pending Elan/Veron review").all())
        self.assertEqual(count(report, "orders.missing.payment_method"), 1)

    def test_date_only_order_does_not_create_false_same_day_error(self):
        data = fixtures()
        report = analyse(data)
        self.assertEqual(count(report, "joins.order_before_customer"), 0)
        data["orders"].loc[0, "order_date"] = "2024-01-09"
        self.assertEqual(count(analyse(data), "joins.order_before_customer"), 1)
        data["orders"].loc[0, "order_date"] = "2024-01-10 14:00:00"
        self.assertEqual(count(analyse(data), "joins.order_before_customer"), 1)

    def test_ambiguous_invalid_and_missing_dates_are_separate(self):
        values = pd.Series(["02/03/2024", "2024-02-30", "", "13/01/2024", "2024/03/02"])
        parsed, invalid, ambiguous = parse_dates(values)
        self.assertEqual(ambiguous.tolist(), [True, False, False, False, False])
        self.assertEqual(invalid.tolist(), [False, True, False, False, False])
        self.assertTrue(parsed.iloc[:3].isna().all())
        self.assertEqual(parsed.iloc[3].day, 13)

    def test_country_normalisation_does_not_allow_cross_country_id_join(self):
        data = fixtures()
        data["labels"].loc[0, "country_code"] = " my "
        report = analyse(data)
        self.assertEqual(count(report, "joins.orders_without_labels"), 0)
        self.assertEqual(count(report, "labels.country_format"), 1)
        extra = data["orders"].iloc[[0]].copy()
        extra["country_code"] = "PK"
        data["orders"] = pd.concat([data["orders"], extra], ignore_index=True)
        report = analyse(data)
        self.assertEqual(count(report, "orders.duplicate_keys"), 0)
        self.assertEqual(count(report, "joins.orders_without_labels"), 1)
        self.assertEqual(count(report, "joins.orders_without_labels.country_mismatch"), 1)

    def test_duplicate_counterpart_is_not_arbitrarily_selected(self):
        data = fixtures()
        extra = data["labels"].iloc[[0]].copy()
        extra["is_fraud"] = "1"
        extra["country_code"] = "my"
        data["labels"] = pd.concat([data["labels"], extra], ignore_index=True)
        report = analyse(data)
        self.assertEqual(count(report, "labels.duplicate_keys"), 2)
        self.assertEqual(report.profiles["chronology_coverage"].iloc[0]["uniquely_linked_orders"], 1)

    def test_blank_join_keys_do_not_match_each_other(self):
        data = fixtures()
        data["orders"].loc[0, "order_id"] = ""
        data["labels"].loc[0, "order_id"] = ""
        report = analyse(data)
        self.assertEqual(count(report, "orders.missing.order_id"), 1)
        self.assertEqual(count(report, "labels.missing.order_id"), 1)
        coverage = report.profiles["join_counts"].set_index("relationship").loc["orders -> labels"]
        self.assertEqual(coverage["missing_key_rows_excluded"], 1)
        self.assertEqual(coverage["matched_left_rows"], 1)
        self.assertEqual(report.profiles["chronology_coverage"].iloc[0]["uniquely_linked_orders"], 1)

    def test_numeric_boundaries_and_comparison_coverage(self):
        data = fixtures()
        data["customers"].loc[0, "num_orders_last_50days"] = "bad"
        data["customers"].loc[0, "num_cancelled_orders_last_50days"] = "9"
        data["customers"].loc[1, "num_refund_orders_last_50days"] = "4"
        data["orders"]["num_items_ordered"] = ["0", "2.5"]
        data["orders"]["order_value"] = ["-1", "inf"]
        data["orders"]["refund_value"] = ["2", "1"]
        report = analyse(data)
        self.assertEqual(count(report, "orders.zero_items"), 1)
        self.assertEqual(count(report, "orders.fractional.num_items_ordered"), 1)
        self.assertEqual(count(report, "orders.negative.order_value"), 1)
        self.assertEqual(count(report, "orders.numeric.order_value"), 1)
        self.assertEqual(count(report, "customers.exceeds.num_cancelled_orders_last_50days"), 0)
        self.assertEqual(count(report, "customers.exceeds.num_refund_orders_last_50days"), 1)
        check = report.checks.set_index("check_id").loc["customers.exceeds.num_cancelled_orders_last_50days"]
        self.assertEqual(check["rows_checked"], 1)

    def test_no_invented_label_or_mobile_semantics(self):
        data = fixtures()
        data["labels"]["is_fraud"] = ["0.0", "unknown"]
        data["customers"].loc[0, "mobile_verified"] = "yes"
        report = analyse(data)
        self.assertEqual(count(report, "labels.fraud_format"), 1)
        self.assertEqual(count(report, "labels.invalid_fraud"), 1)
        self.assertEqual(count(report, "customers.mobile_encoding"), 1)
        self.assertEqual(data["labels"].loc[1, "is_fraud"], "unknown")

    def test_repeated_character_id_is_only_a_heuristic(self):
        data = fixtures()
        data["customers"].loc[0, "customer_id"] = "aaaa1"
        data["labels"].loc[0, "customer_id"] = "aaaa1"
        report = analyse(data)
        check = report.checks.set_index("check_id").loc["customers.repeated_id_characters.customer_id"]
        self.assertEqual(check["affected_rows"], 1)
        self.assertEqual(check["classification"], "Heuristic only")
        self.assertEqual(count(report, "joins.labels_without_customers"), 0)
        self.assertEqual(report.profiles["orphan_id_patterns"]["orphan_rows_with_repeated_id_pattern"].sum(), 0)

    def test_loader_preserves_blank_values_and_fingerprints(self):
        with TemporaryDirectory(prefix="pbi02-test-") as folder:
            data = fixtures()
            data["orders"].loc[0, "payment_method"] = ""
            for name, filename in FILES.items():
                data[name].to_csv(Path(folder) / filename, index=False)
            loaded, before = load_inputs(folder)
            analyse(loaded, before)
            _, after = load_inputs(folder)
            assert_frame_equal(before, after)
            self.assertEqual(loaded["orders"].loc[0, "payment_method"], "")
            self.assertEqual(loaded["orders"].loc[0, "num_items_ordered"], "1.0")

    def test_missing_columns_fail_clearly(self):
        data = fixtures()
        data["orders"] = data["orders"].drop(columns="order_id")
        with self.assertRaisesRegex(ValueError, "orders: missing required columns.*order_id"):
            analyse(data)


if __name__ == "__main__":
    unittest.main()

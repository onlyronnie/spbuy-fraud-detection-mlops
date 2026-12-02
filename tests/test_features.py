"""Synthetic behavior evidence for #129; not historical timing validation."""

import unittest

import numpy as np
import pandas as pd
from pandas.testing import assert_frame_equal

from src.ml.features import (
    CATEGORICAL_FEATURE_COLUMNS, FEATURE_COLUMNS, NUMERIC_FEATURE_COLUMNS,
    build_features,
)


def order_frame(data=None, **kwargs):
    frame = pd.DataFrame(data, **kwargs)
    for column, value in zip(CATEGORICAL_FEATURE_COLUMNS, ["credit card", "delivery", "MY"]):
        if column not in frame:
            frame[column] = value
    return frame


class FeatureTests(unittest.TestCase):
    def test_formulas_and_zero_amount(self):
        result = build_features(order_frame({"order_value": [20, 0, 662.88],
                                             "num_items_ordered": [4, 1, 2]}))
        np.testing.assert_allclose(result.log_order_value, np.log1p([20, 0, 662.88]))
        np.testing.assert_allclose(result.order_value_per_item, [5, 0, 331.44])

    def test_bad_counts_do_not_destroy_valid_amount_feature(self):
        counts = [0, -1, 1.5, None, "bad", np.inf, True]
        result = build_features(order_frame({"order_value": [10] * len(counts),
                                             "num_items_ordered": counts}))
        self.assertTrue(result.order_value_per_item.isna().all())
        np.testing.assert_allclose(result.log_order_value, np.log1p(10))

    def test_invalid_amounts_stay_missing(self):
        amounts = [None, pd.NA, "", "bad", -1, np.inf, -np.inf, True]
        result = build_features(order_frame({"order_value": amounts,
                                             "num_items_ordered": [1] * len(amounts)}))
        self.assertTrue(result[list(NUMERIC_FEATURE_COLUMNS)].isna().all().all())

    def test_numeric_strings_and_nullable_numbers(self):
        strings = build_features(order_frame({"order_value": ["20.0", " 0 "],
                                              "num_items_ordered": ["4.0", "1"]}))
        numbers = build_features(order_frame({"order_value": pd.Series([20, 0], dtype="Float64"),
                                              "num_items_ordered": pd.Series([4, 1], dtype="Int64")}))
        assert_frame_equal(strings, numbers)

    def test_missing_columns_fail_with_actionable_error(self):
        with self.assertRaisesRegex(ValueError, "num_items_ordered"):
            build_features(order_frame({"order_value": [1]}))

    def test_duplicate_columns_fail(self):
        with self.assertRaisesRegex(ValueError, "unique column"):
            build_features(order_frame([[1, 2, 3]], columns=["order_value", "order_value", "num_items_ordered"]))

    def test_preserves_duplicate_index_row_order_and_source(self):
        source = order_frame({"order_value": [20, 0], "num_items_ordered": [4, 1]}, index=[7, 7])
        before = source.copy(deep=True)
        result = build_features(source)
        assert_frame_equal(source, before)
        self.assertEqual(result.index.tolist(), [7, 7])
        self.assertEqual(result.order_value_per_item.tolist(), [5, 0])

    def test_empty_frame_has_stable_mixed_input_schema(self):
        result = build_features(order_frame(columns=["order_value", "num_items_ordered"]))
        self.assertEqual(tuple(result.columns), FEATURE_COLUMNS)
        self.assertTrue(result.empty)
        self.assertTrue(all(result[c].dtype == np.dtype("float64") for c in NUMERIC_FEATURE_COLUMNS))
        self.assertTrue(all(result[c].dtype == object for c in CATEGORICAL_FEATURE_COLUMNS))

    def test_leakage_and_history_never_pass_through_or_affect_features(self):
        source = order_frame({"order_value": [20], "num_items_ordered": [4]})
        expected = build_features(source)
        for field in ["is_fraud", "refund_value", "num_orders_last_50days",
                      "num_cancelled_orders_last_50days", "num_refund_orders_last_50days",
                      "total_payment_last_50days", "num_associated_customers",
                      "mobile_verified", "first_order_datetime", "order_id", "customer_id",
                      "flag_refund_exceeds_order", "unknown_future_column"]:
            source[field] = 999
        assert_frame_equal(build_features(source), expected)
        source.loc[:, "is_fraud"] = 0
        source.loc[:, "refund_value"] = 0
        assert_frame_equal(build_features(source), expected)

    def test_raw_categories_are_preserved_without_encoding_or_vocabulary_learning(self):
        source = order_frame({"order_value": [20, 0], "num_items_ordered": [4, 1],
                              "payment_method": ["credit card", "new_provider"],
                              "collect_type": ["delivery", "pickup"], "country_code": ["MY", "PH"]})
        result = build_features(source)
        self.assertEqual(tuple(result.columns), FEATURE_COLUMNS)
        for column in CATEGORICAL_FEATURE_COLUMNS:
            self.assertEqual(result[column].tolist(), source[column].tolist())

    def test_categorical_nulls_and_blanks_remain_missing(self):
        for column in CATEGORICAL_FEATURE_COLUMNS:
            with self.subTest(column=column):
                source = order_frame({"order_value": [1] * 5, "num_items_ordered": [1] * 5,
                                      column: [None, pd.NA, "", "  ", "unknown"]})
                result = build_features(source)
                self.assertTrue(result[column].iloc[:4].isna().all())
                self.assertEqual(result[column].iloc[4], "unknown")

    def test_missing_categorical_source_column_is_a_schema_error(self):
        for column in CATEGORICAL_FEATURE_COLUMNS:
            with self.subTest(column=column):
                source = order_frame({"order_value": [1], "num_items_ordered": [1]}).drop(columns=column)
                with self.assertRaisesRegex(ValueError, column):
                    build_features(source)

    def test_batch_partition_and_order_do_not_change_features(self):
        source = order_frame({"order_value": [10, 20, 0, None],
                               "num_items_ordered": [1, 4, 1, 2]})
        expected = build_features(source)
        actual = pd.concat([build_features(source.iloc[:2]), build_features(source.iloc[2:])])
        assert_frame_equal(actual, expected)
        assert_frame_equal(build_features(source.iloc[::-1]).iloc[::-1], expected)


if __name__ == "__main__":
    unittest.main()

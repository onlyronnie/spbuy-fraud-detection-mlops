"""Independent #130 checks, not a production training entry point or PBI-05 join."""

from pathlib import Path
import unittest

import numpy as np
import pandas as pd
from pandas.testing import assert_frame_equal
from sklearn.compose import ColumnTransformer
from sklearn.impute import SimpleImputer
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

from src.data.clean import clean_batch, load_batch
from src.ml.features import (
    CATEGORICAL_FEATURE_COLUMNS, FEATURE_COLUMNS, NUMERIC_FEATURE_COLUMNS,
    build_features,
)


class PreprocessingTests(unittest.TestCase):
    def test_existing_synthetic_new_batches_use_common_feature_function(self):
        folder = Path(__file__).parent / "fixtures" / "batches"
        for suffix in ["practice_valid", "practice_dirty", "practice_invalid_rows"]:
            with self.subTest(suffix=suffix):
                cleaned = clean_batch(load_batch(folder, suffix))
                before = cleaned.orders.copy(deep=True)
                result = build_features(cleaned.orders)
                self.assertEqual(len(result), len(cleaned.orders))
                self.assertEqual(tuple(result.columns), FEATURE_COLUMNS)
                assert_frame_equal(cleaned.orders, before)
                parts = [build_features(cleaned.orders.iloc[:10]),
                         build_features(cleaned.orders.iloc[10:])]
                assert_frame_equal(pd.concat(parts), result)

    def test_sklearn_pipeline_learns_only_from_training_rows(self):
        # The repository has no application training interface yet. Use its
        # existing sklearn dependency to demonstrate the fit/transform contract.
        train = build_features(pd.DataFrame({"order_value": [0, 8, None],
                                            "num_items_ordered": [1, 2, 1],
                                            "payment_method": ["credit card", "cash", None],
                                            "collect_type": ["delivery", "pickup", None],
                                            "country_code": ["MY", "PH", None]}))
        heldout = build_features(pd.DataFrame({"order_value": [1000000, None],
                                              "num_items_ordered": [1, 1],
                                              "payment_method": ["heldout_only", None],
                                              "collect_type": ["new_collection", None],
                                              "country_code": ["ZZ", None]}))
        numeric = Pipeline([("impute", SimpleImputer(strategy="median")),
                            ("scale", StandardScaler())])
        categorical = Pipeline([("impute", SimpleImputer(strategy="most_frequent")),
                                ("encode", OneHotEncoder(handle_unknown="ignore", sparse_output=False))])
        preprocessing = ColumnTransformer([
            ("numeric", numeric, list(NUMERIC_FEATURE_COLUMNS)),
            ("category", categorical, list(CATEGORICAL_FEATURE_COLUMNS)),
        ])
        preprocessing.fit(train)
        fitted_num = preprocessing.named_transformers_["numeric"]
        fitted_cat = preprocessing.named_transformers_["category"]
        np.testing.assert_allclose(fitted_num["impute"].statistics_, [np.log1p(8) / 2, 2])
        np.testing.assert_allclose(fitted_num["scale"].mean_, [np.log1p(8) / 2, 2])
        self.assertEqual([v.tolist() for v in fitted_cat["encode"].categories_],
                         [["cash", "credit card"], ["delivery", "pickup"], ["MY", "PH"]])
        self.assertEqual(fitted_cat["impute"].statistics_.tolist(), ["cash", "delivery", "MY"])
        before = fitted_num["scale"].mean_.copy()
        transformed = preprocessing.transform(heldout)
        self.assertTrue(np.isfinite(transformed).all())
        # All three unseen categories map to zeros; missing categories use
        # training modes, without expanding the fitted one-hot vocabulary.
        np.testing.assert_array_equal(transformed[0, 2:], np.zeros(6))
        np.testing.assert_array_equal(transformed[1, 2:], [1, 0, 1, 0, 1, 0])
        np.testing.assert_array_equal(fitted_num["scale"].mean_, before)
        self.assertEqual(fitted_cat["impute"].statistics_.tolist(), ["cash", "delivery", "MY"])
        self.assertEqual([v.tolist() for v in fitted_cat["encode"].categories_],
                         [["cash", "credit card"], ["delivery", "pickup"], ["MY", "PH"]])


if __name__ == "__main__":
    unittest.main()

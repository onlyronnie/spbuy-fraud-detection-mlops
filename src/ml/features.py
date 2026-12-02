"""Deterministic order-review features for PBI-06 (#129).

Input is a cleaned order frame, or the future verified labelled-order frame.
Only explicitly selected outputs are returned; labels, identifiers, refund
values and unverified customer snapshots can never pass through to a model.
No fitting, imputation, database writes or data-dependent thresholds occur here.
See docs/features.md for timing assumptions and outstanding integration checks.
"""

import numpy as np
import pandas as pd


NUMERIC_FEATURE_COLUMNS = ("log_order_value", "order_value_per_item")
CATEGORICAL_FEATURE_COLUMNS = ("payment_method", "collect_type", "country_code")
SOURCE_COLUMNS = ("order_value", "num_items_ordered", *CATEGORICAL_FEATURE_COLUMNS)
FEATURE_COLUMNS = (*NUMERIC_FEATURE_COLUMNS, *CATEGORICAL_FEATURE_COLUMNS)


def build_features(orders: pd.DataFrame) -> pd.DataFrame:
    """Return two engineered and three raw categorical order-review inputs.

    Missing required columns and duplicate column names are schema errors.
    Missing/malformed/nonfinite/negative numeric values become NaN, never fabricated
    zeros. Item counts must additionally be positive whole numbers. A bad item
    count affects only the ratio; zero order value remains a legitimate zero.
    Categorical values are copied from the cleaned review-time order unchanged;
    null/blank cells become np.nan in object columns for sklearn imputation.
    No vocabulary is learned and unseen nonblank categories are retained.
    The caller fits imputation and encoding on training data only. Customer
    snapshot columns remain excluded regardless of whether they are present.
    """
    if not orders.columns.is_unique:
        raise ValueError("Feature input must have unique column names")
    missing = [column for column in SOURCE_COLUMNS if column not in orders]
    if missing:
        raise ValueError(f"Missing feature source columns: {missing}")

    def numeric(column):
        values = pd.to_numeric(orders[column], errors="coerce").astype("float64")
        # Boolean values are flags, not order amounts or item counts.
        boolean = orders[column].map(lambda value: isinstance(value, (bool, np.bool_)))
        return values.where(np.isfinite(values) & ~boolean)

    amount = numeric("order_value")
    amount = amount.where(amount.ge(0))
    count = numeric("num_items_ordered")
    count = count.where(count.gt(0) & count.mod(1).eq(0))
    ratio = amount / count
    result = pd.DataFrame({
        "log_order_value": np.log1p(amount),
        "order_value_per_item": ratio.where(np.isfinite(ratio)),
    }, index=orders.index)
    for column in CATEGORICAL_FEATURE_COLUMNS:
        values = orders[column].astype(object)
        missing = values.isna() | values.astype("string").str.strip().eq("").fillna(False)
        result[column] = values.mask(missing, np.nan)
    return result

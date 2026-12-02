"""Read-only feature-side reconciliation for #130; never loads or trains."""

import numpy as np
import pandas as pd

from src.data.quality import COLUMNS
from src.ml.features import build_features, FEATURE_COLUMNS, CATEGORICAL_FEATURE_COLUMNS

KEY = ["country_code", "order_id"]
BUSINESS_COLUMNS = tuple(dict.fromkeys(c for columns in COLUMNS.values() for c in columns))
NUMERIC = {"order_value", "num_items_ordered", "refund_value", "is_fraud",
           "num_orders_last_50days", "num_cancelled_orders_last_50days",
           "num_refund_orders_last_50days", "total_payment_last_50days",
           "num_associated_customers"}


def verify_features(joined):
    """Check row/schema/formula parity without changing joined business values."""
    before = joined.copy(deep=True)
    output = build_features(joined)
    pd.testing.assert_frame_equal(joined, before)
    if len(output) != len(joined) or not output.index.equals(joined.index):
        raise AssertionError("Feature rows/index changed")
    if tuple(output.columns) != FEATURE_COLUMNS:
        raise AssertionError("Unexpected model-input schema")
    amount = pd.to_numeric(joined.order_value, errors="coerce").astype(float)
    amount = amount.where(np.isfinite(amount) & amount.ge(0))
    count = pd.to_numeric(joined.num_items_ordered, errors="coerce").astype(float)
    count = count.where(np.isfinite(count) & count.gt(0) & count.mod(1).eq(0))
    np.testing.assert_allclose(output.log_order_value, np.log1p(amount), equal_nan=True)
    np.testing.assert_allclose(output.order_value_per_item, amount / count, equal_nan=True)
    for column in CATEGORICAL_FEATURE_COLUMNS:
        values = joined[column].astype(object)
        missing = values.isna() | values.astype("string").str.strip().eq("").fillna(False)
        pd.testing.assert_series_equal(output[column], values.mask(missing, np.nan))
    return {"rows": len(output), "columns": list(output.columns),
            "missing": output.isna().sum().astype(int).to_dict()}


def reconcile_readback(joined, readback, batch_id):
    """Compare a complete identified-batch view export with cleaned joined data.

    The caller obtains readback using existing read-only access. This function
    cannot establish that an exported file is authentic/live RDS evidence.
    Never print differing business records or credentials in failure messages.
    """
    if not batch_id or not batch_id.strip():
        raise ValueError("An identified batch_id is required")
    for frame in (joined, readback):
        if not frame.columns.is_unique or not set(BUSINESS_COLUMNS).issubset(frame):
            raise ValueError("Missing or duplicate business columns")
        if frame[KEY].isna().any().any() or frame.duplicated(KEY).any():
            raise ValueError("Null or duplicate order key")
    for column in ("order_batch_id", "snapshot_batch_id"):
        if column not in readback or not readback[column].eq(batch_id).all():
            raise ValueError("Missing or incorrect batch/snapshot reference")
    left = joined.set_index(KEY).sort_index()
    right = readback.set_index(KEY).sort_index()
    if not left.index.equals(right.index):
        raise AssertionError("Readback order-key coverage differs")
    for column in BUSINESS_COLUMNS:
        if column in KEY:
            continue
        a, b = left[column], right[column]
        if not np.array_equal(a.isna().to_numpy(), b.isna().to_numpy()):
            raise AssertionError(f"NULL pattern differs: {column}")
        keep = a.notna()
        a, b = a[keep], b[keep]
        if column in NUMERIC:
            # DOUBLE readback may differ in its final representation only.
            match = np.allclose(pd.to_numeric(a, errors="raise"),
                                pd.to_numeric(b, errors="raise"), rtol=1e-9, atol=1e-9)
        elif column in {"order_date", "first_order_datetime"}:
            match = np.array_equal(pd.to_datetime(a, errors="raise"),
                                   pd.to_datetime(b, errors="raise"))
        elif column == "mobile_verified":
            # Nullable MySQL TINYINT can be exported by pandas as 1.0/0.0.
            # Accept those exact boolean representations, not arbitrary numbers.
            tokens = {"true": True, "false": False, "1": True, "0": False,
                      "1.0": True, "0.0": False}
            a = a.astype("string").str.lower().map(tokens)
            b = b.astype("string").str.lower().map(tokens)
            match = a.notna().all() and b.notna().all() and np.array_equal(a, b)
        else:
            match = np.array_equal(a.astype(str), b.astype(str))
        if not match:
            raise AssertionError(f"Business values differ: {column}")
    return {"rows": len(right), "batch_id": batch_id,
            "business_columns_checked": len(BUSINESS_COLUMNS),
            "scope": "identified-batch joined view; not full loader/idempotence verification"}

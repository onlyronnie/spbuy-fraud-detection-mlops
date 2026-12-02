"""PBI-32: read all eligible labelled orders (every loaded batch) from RDS as one checked dataset.

Returns clean business values only. No splitting, scaling or encoding happens here:
that belongs to the PBI-18 evaluation protocol and each model's training pipeline.

Usage:
    python -m src.db.training_data
"""
import hashlib
from time import perf_counter

import pandas as pd
from sqlalchemy import text

KEY_COLUMNS = ["country_code", "order_id"]
LABEL_COLUMN = "is_fraud"
PROVENANCE_COLUMNS = ["customer_id", "order_batch_id", "snapshot_batch_id"]

# Order fields known at order review (PBI-06 docs/features.md); build_features() picks its inputs from these.
ORDER_COLUMNS = ["payment_method", "collect_type", "order_value", "num_items_ordered", "order_date"]

# Customer-history fields NOT returned: PBI-06 found no as-of timestamp proving they were known
# when the order was placed. Kept in RDS for analytics only.
EXCLUDED_HISTORY_COLUMNS = {
    "mobile_verified": "customer attribute with no verification time; may change after the order",
    "num_orders_last_50days": "50-day counter with no as-of time or event membership",
    "num_cancelled_orders_last_50days": "50-day counter with no as-of time or event membership",
    "num_refund_orders_last_50days": "50-day counter with no as-of time or event membership",
    "total_payment_last_50days": "50-day counter with no as-of time or event membership",
    "num_associated_customers": "association count with no definition or as-of time",
    "first_order_datetime": "tenure semantics unverified (PBI-06 deferred account_age_days)",
    "refund_value": "outcome after the order (refund) - leakage",
}

OUTPUT_COLUMNS = KEY_COLUMNS + PROVENANCE_COLUMNS + ORDER_COLUMNS + [LABEL_COLUMN]

DATASET_SQL = text(f"SELECT {', '.join(OUTPUT_COLUMNS)} FROM labelled_orders")


class DatasetError(Exception):
    
    """The dataset failed a check and must not be used for training."""


def fetch_labelled_orders(engine, *, phases=None):

    """T01: every fully matched labelled order from every loaded batch, with keys and provenance."""
    started = perf_counter()
    with engine.connect() as conn:
        if phases is None:
            return pd.read_sql(DATASET_SQL, conn)
        connected = perf_counter()
        if conn.dialect.driver == 'mysqlconnector':
            # The compressed native connector returns tuples directly. Avoid
            # wrapping all rows before pandas constructs the exact same frame.
            with conn.connection.driver_connection.cursor(buffered=True) as cursor:
                cursor.execute(str(DATASET_SQL))
                executed = perf_counter()
                columns = list(cursor.column_names)
                rows = cursor.fetchall()
                fetched = perf_counter()
        else:
            result = conn.execute(DATASET_SQL)
            executed = perf_counter()
            columns = list(result.keys())
            rows = result.fetchall()
            fetched = perf_counter()
    frame = pd.DataFrame.from_records(rows, columns=columns, coerce_float=True)
    phases.update(connection=connected - started, buffered_execute_and_transfer=executed - connected,
                  client_fetch=fetched - executed,
                  construction_and_connection_return=perf_counter() - fetched)
    return frame


def check_dataset(df):

    """T03: stop with DatasetError if keys, labels or provenance are wrong. Returns a count report."""
    problems = []
    missing = [c for c in OUTPUT_COLUMNS if c not in df.columns]

    if missing:
        raise DatasetError(f"missing columns: {missing}")
    
    leaked = sorted(set(EXCLUDED_HISTORY_COLUMNS) & set(df.columns))

    if leaked:
        problems.append(f"excluded history columns present: {leaked}")

    if df.empty:
        problems.append("no labelled orders")
    null_keys = int(df[KEY_COLUMNS].isna().any(axis=1).sum())

    if null_keys:
        problems.append(f"{null_keys} rows with a missing key")
    dup_keys = int(df.duplicated(subset=KEY_COLUMNS).sum())

    if dup_keys:
        problems.append(f"{dup_keys} duplicate (country_code, order_id) rows")
    bad_labels = int((~df[LABEL_COLUMN].isin([0, 1])).sum())

    if bad_labels:
        problems.append(f"{bad_labels} labels not 0/1")
    no_batch = int(df["order_batch_id"].isna().sum())

    if no_batch:
        problems.append(f"{no_batch} rows without order_batch_id")
    no_snapshot = int(df["snapshot_batch_id"].isna().sum())

    if no_snapshot:
        problems.append(f"{no_snapshot} rows without a customer snapshot")

    if problems:
        raise DatasetError("; ".join(problems))

    per_batch = (df.groupby("order_batch_id")[LABEL_COLUMN].agg(rows="size", fraud="sum")
                 .astype(int).to_dict(orient="index"))
    
    return {"rows": len(df), "fraud": int(df[LABEL_COLUMN].sum()), "batches": per_batch}


def dataset_version(df):

    """T03: same rows and values -> same version string; any change -> a different one."""
    # Sort key positions and reorder the hashes, avoiding a sorted copy of
    # every business column. The digest still uses canonical key order.
    positions = df[KEY_COLUMNS].reset_index(drop=True).sort_values(KEY_COLUMNS).index
    row_hashes = pd.util.hash_pandas_object(df[OUTPUT_COLUMNS], index=False).to_numpy()[positions]
    digest = hashlib.sha256(row_hashes.tobytes()).hexdigest()[:12]
    batches = "+".join(sorted(df["order_batch_id"].astype(str).unique()))

    return f"{batches}_n{len(df)}_{digest}"


def load_training_data(engine=None, *, phases=None):

    """Fetch, check and version the cumulative labelled dataset. Returns (df, version, report)."""
    if engine is None:
        from src.db.connection import get_engine
        engine = get_engine()

    df = fetch_labelled_orders(engine) if phases is None else fetch_labelled_orders(engine, phases=phases)
    started = perf_counter()
    report = check_dataset(df)                         # check first: a NULL label must be a DatasetError
    checked = perf_counter()
    df[LABEL_COLUMN] = df[LABEL_COLUMN].astype(int)    # safe now, every label is 0 or 1
    normalized = perf_counter()
    version = dataset_version(df)
    if phases is not None:
        phases.update(validation=checked - started, normalization=normalized - checked,
                      fingerprint=perf_counter() - normalized)
    return df, version, report


if __name__ == "__main__":
    import time
    started = time.perf_counter()
    data, version, report = load_training_data()
    print(f"dataset_version: {version}")
    print(f"rows: {report['rows']:,} | fraud: {report['fraud']:,} ({report['fraud'] / report['rows']:.2%})")
    for batch, counts in report["batches"].items():
        print(f"  batch {batch}: {counts['rows']:,} rows, {counts['fraud']:,} fraud")
    print("columns:", ", ".join(data.columns))
    print("excluded history fields:", ", ".join(EXCLUDED_HISTORY_COLUMNS))
    print(f"seconds: {time.perf_counter() - started:.1f}")

"""PBI-11: shared RDS loader for one cleaned batch (base data now, new batches in PBI-31).

Follows docs/database_schema.md (PBI-09):
  * new key -> insert; same key + same values -> skip; same key + different
    values -> reject (never overwrite) and record in batch_runs.message
  * customers keep one identity row; every batch adds its own customer snapshot
  * a new label points to this batch's snapshot of its customer, or the latest
    earlier one; older labels are never re-pointed
  * the whole batch is one transaction; on any error it is rolled back and
    batch_runs.status becomes 'failed'
  * rerunning the same batch inserts nothing

PBI-31 (new batches): load_new_batch() validates and cleans an incoming batch (PBI-28/29),
loads it with the same functions, logs inserted/updated/skipped/rejected per table, and
records "post-load steps pending" so a batch whose retraining/logging fails after the
commit can be found and rerun safely. A failed rerun of an already-loaded batch stays
'loaded' (its rows are still committed) with the error in the message.

Usage:
    python -m src.db.load --data-dir data/raw --suffix base --batch-id base
    python -m src.db.load --incoming --data-dir data/incoming/<execution-id> --batch-id <batch-id>
"""

import argparse
import logging
import math
import time

import pandas as pd
from sqlalchemy import create_engine, text

from src.config import load_settings
from src.data.clean import FatalBatchError, clean_batch, load_batch
from src.etl.clean_incoming import clean_incoming

CHUNK = 5000
LOAD_TABLES = ("customer_snapshots", "orders", "labels")
log = logging.getLogger("spbuy.etl")

# Columns stored per table (key columns first). batch_id is added by the loader.
COLUMNS = {
    "orders": ["country_code", "order_id", "collect_type", "payment_method", "order_value",
               "num_items_ordered", "refund_value", "order_date", "flag_collect_unknown",
               "flag_invalid_order_date", "flag_invalid_number", "flag_negative_number",
               "flag_refund_exceeds_order", "flag_order_before_customer"],
    "labels": ["country_code", "order_id", "customer_id", "is_fraud"],
    "customer_snapshots": ["country_code", "customer_id", "mobile_verified",
                           "num_orders_last_50days", "num_cancelled_orders_last_50days",
                           "num_refund_orders_last_50days", "total_payment_last_50days",
                           "num_associated_customers", "first_order_datetime",
                           "flag_mobile_unrecognised", "flag_invalid_first_order_datetime",
                           "flag_invalid_number", "flag_negative_number"],
}
KEYS = {"orders": ["country_code", "order_id"],
        "labels": ["country_code", "order_id"],
        "customer_snapshots": ["country_code", "customer_id", "batch_id"]}


def engine_from_settings(settings=None):
    """SQLAlchemy engine for the RDS (PBI-10 can replace this with its shared helper)."""
    settings = settings or load_settings()
    return create_engine(settings.rds_url(), pool_pre_ping=True,
                         connect_args={"connect_timeout": 15})


def _records(frame, columns):
    """DataFrame rows as tuples with NaN/NaT -> None and numpy types -> Python types."""
    out = []
    for row in frame[columns].itertuples(index=False, name=None):
        values = []
        for value in row:
            if value is None or value is pd.NaT or value is pd.NA:
                values.append(None)
            elif isinstance(value, float) and math.isnan(value):
                values.append(None)
            elif isinstance(value, pd.Timestamp):
                values.append(value.to_pydatetime())
            elif hasattr(value, "item"):
                values.append(value.item())
            else:
                values.append(value)
        out.append(tuple(values))
    return out


def _stage(connection, table, frame, columns):
    """Copy one table's rows into a session-only staging table."""
    staging = f"stg_{table}"
    connection.execute(text(f"DROP TEMPORARY TABLE IF EXISTS {staging}"))
    connection.execute(text(f"CREATE TEMPORARY TABLE {staging} LIKE {table}"))
    # Staging only holds this batch; drop foreign keys' effect by not referencing them.
    names = ", ".join(columns)
    marks = ", ".join(["%s"] * len(columns))
    sql = f"INSERT INTO {staging} ({names}) VALUES ({marks})"
    rows = _records(frame, columns)
    cursor = connection.connection.cursor()
    try:
        for start in range(0, len(rows), CHUNK):
            cursor.executemany(sql, rows[start:start + CHUNK])
    finally:
        cursor.close()
    return len(rows)


def _compare(connection, table, compare_columns):
    """Count staged rows that are new, already stored with the same values, or conflicting."""
    key = KEYS[table]
    on = " AND ".join(f"t.{c} = s.{c}" for c in key)
    same = " AND ".join(f"t.{c} <=> s.{c}" for c in compare_columns)
    row = connection.execute(text(
        f"SELECT COUNT(*) AS staged, COUNT(t.{key[-1]}) AS existing, "
        f"COALESCE(SUM(t.{key[-1]} IS NOT NULL AND NOT ({same})), 0) AS conflicts "
        f"FROM stg_{table} s LEFT JOIN {table} t ON {on}")).one()
    staged, existing, conflicts = int(row.staged), int(row.existing), int(row.conflicts)
    return {"staged": staged, "new": staged - existing,
            "skipped": existing - conflicts, "rejected": conflicts}


def _insert_new(connection, table, columns):
    key = KEYS[table]
    on = " AND ".join(f"t.{c} = s.{c}" for c in key)
    names = ", ".join(columns)
    picked = ", ".join(f"s.{c}" for c in columns)
    result = connection.execute(text(
        f"INSERT INTO {table} ({names}) SELECT {picked} FROM stg_{table} s "
        f"LEFT JOIN {table} t ON {on} WHERE t.{key[-1]} IS NULL"))
    return result.rowcount


def _set_status(engine, batch_id, finish=False, **fields):
    """Update the batch_runs row. finish=True stamps finished_at with the MySQL clock (UTC),
    the same clock as started_at, so the two times can be compared."""
    sets = [f"{name} = :{name}" for name in fields]
    if finish:
        sets.append("finished_at = CURRENT_TIMESTAMP")
    with engine.begin() as connection:
        connection.execute(text(f"UPDATE batch_runs SET {', '.join(sets)} WHERE batch_id = :batch_id"),
                           {"batch_id": batch_id, **fields})


def _start_batch(engine, batch_id, source):
    """Record the batch as started. Returns True if it was already loaded before.

    started_at/finished_at describe the load that committed the batch's rows. A rerun of
    an already-loaded batch commits nothing new, so it keeps those times. Otherwise the
    snapshot fallback (ORDER BY started_at) would treat the rerun batch as the newest.
    A new or previously failed batch gets a fresh started_at from the MySQL clock.
    """
    with engine.begin() as connection:
        previous = connection.execute(text(
            "SELECT status FROM batch_runs WHERE batch_id = :b FOR UPDATE"), {"b": batch_id}).scalar()
        if previous is None:
            sql = "INSERT INTO batch_runs (batch_id, source, status) VALUES (:b, :s, 'started')"
        elif previous == "loaded":
            sql = "UPDATE batch_runs SET status = 'started', source = :s, message = NULL WHERE batch_id = :b"
        else:
            sql = ("UPDATE batch_runs SET status = 'started', source = :s, message = NULL, "
                   "started_at = CURRENT_TIMESTAMP, finished_at = NULL WHERE batch_id = :b")
        connection.execute(text(sql), {"b": batch_id, "s": source})
    return previous == "loaded"


def load_cleaned_batch(engine, cleaned, batch_id, source=None):
    """Load one CleanResult into RDS as batch `batch_id`. Returns a per-table count report."""
    already_loaded = _start_batch(engine, batch_id, source)

    started = time.perf_counter()
    try:
        with engine.begin() as connection:            # one transaction for the whole batch
            snapshots = cleaned.customers.assign(batch_id=batch_id)
            orders = cleaned.orders.assign(batch_id=batch_id)
            # A label uses this batch's snapshot when its customer is in this batch.
            # Worked out here in pandas: joining two freshly filled temporary
            # tables in MySQL had no statistics and ran for 40+ minutes.
            in_batch = pd.MultiIndex.from_frame(cleaned.labels[["country_code", "customer_id"]]).isin(
                pd.MultiIndex.from_frame(cleaned.customers[["country_code", "customer_id"]]))
            labels = cleaned.labels.assign(batch_id=batch_id,
                                           snapshot_batch_id=[batch_id if hit else None
                                                              for hit in in_batch])
            snap_cols = COLUMNS["customer_snapshots"] + ["batch_id"]
            order_cols = COLUMNS["orders"] + ["batch_id"]
            label_cols = COLUMNS["labels"] + ["batch_id", "snapshot_batch_id"]
            _stage(connection, "customer_snapshots", snapshots, snap_cols)
            _stage(connection, "orders", orders, order_cols)
            _stage(connection, "labels", labels, label_cols)

            report = {
                "customer_snapshots": _compare(connection, "customer_snapshots",
                                               COLUMNS["customer_snapshots"][2:]),
                "orders": _compare(connection, "orders", COLUMNS["orders"][2:]),
                "labels": _compare(connection, "labels", ["customer_id", "is_fraud"]),
            }

            # Customer identities first (existing ones are kept as they are).
            new_customers = connection.execute(text(
                "INSERT IGNORE INTO customers (country_code, customer_id, first_batch_id) "
                "SELECT country_code, customer_id, batch_id FROM stg_customer_snapshots")).rowcount
            _insert_new(connection, "customer_snapshots", snap_cols)
            _insert_new(connection, "orders", order_cols)

            # Customer not in this batch: use the latest earlier snapshot (indexed lookup
            # on the real table; few rows for the base load).
            connection.execute(text(
                "UPDATE stg_labels l SET snapshot_batch_id = ("
                " SELECT s.batch_id FROM customer_snapshots s JOIN batch_runs b ON b.batch_id = s.batch_id"
                " WHERE s.country_code = l.country_code AND s.customer_id = l.customer_id"
                " ORDER BY b.started_at DESC, s.batch_id DESC LIMIT 1)"
                " WHERE l.snapshot_batch_id IS NULL"))
            _insert_new(connection, "labels", label_cols)

        report["customers"] = {"new": new_customers}
        rejected = {t: r["rejected"] for t, r in report.items() if r.get("rejected")}
        message = (f"rejected (same key, different values): {rejected}" if rejected else None)
        _set_status(engine, batch_id, finish=not already_loaded, status="loaded",
                    customers_rows=report["customer_snapshots"]["staged"],
                    orders_rows=report["orders"]["staged"],
                    labels_rows=report["labels"]["staged"], message=message)
        report["seconds"] = round(time.perf_counter() - started, 1)
        return report
    except Exception as error:
        reason = f"Load failed ({type(error).__name__})"
        # A rerun of a batch that was already loaded rolled back only its own (empty) work:
        # the earlier rows are still committed, so the batch stays 'loaded' with the error noted.
        status = "loaded" if already_loaded else "failed"
        prefix = "rerun failed, earlier load kept: " if already_loaded else ""
        _set_status(engine, batch_id, finish=not already_loaded, status=status,
                    message=prefix + reason)
        raise


def record_post_load(engine, batch_id, step, state, detail=""):
    """Add one post-commit step result to batch_runs.message, e.g. ('retrain', 'failed', ...).

    The rows stay committed and the status stays 'loaded'; the message shows which later
    step is pending, failed or done, so the batch can be found and rerun (a rerun inserts
    nothing new). Later stages (PBI-34/35/37) call this after retraining and logging.
    """
    entry = f"post_load {step}: {state}" + (f" ({detail})" if detail else "")
    with engine.begin() as connection:
        connection.execute(text(
            "UPDATE batch_runs SET message = CONCAT_WS('\\n', message, :entry) WHERE batch_id = :b"),
            {"entry": entry[:1000], "b": batch_id})


def batch_state(engine, batch_id):
    """(status, message) for one batch, or (None, None) if it was never started."""
    with engine.connect() as connection:
        row = connection.execute(text("SELECT status, message FROM batch_runs WHERE batch_id = :b"),
                                 {"b": batch_id}).first()
    return (row.status, row.message) if row else (None, None)


def load_counts(report, batch_id):
    """inserted / updated / skipped / rejected per table. Updated is always 0: the PBI-09 policy
    never overwrites a stored row (same key + different values is rejected instead)."""
    return [{"batch_id": batch_id, "table": table, "inserted": report[table]["new"], "updated": 0,
             "skipped": report[table]["skipped"], "rejected": report[table]["rejected"]}
            for table in LOAD_TABLES]


def load_new_batch(engine, data_dir, batch_id, out_dir=None):
    """PBI-31: validate + clean (PBI-28/29), then load one new batch. Returns (report, counts).

    A fatal batch stops in validation before any RDS write. After the commit the batch is
    marked 'post_load pending' until retraining and MLflow logging record their result.
    """
    cleaned, clean_counts, _ = clean_incoming(data_dir, batch_id, out_dir)
    report = load_cleaned_batch(engine, cleaned, batch_id, source=str(data_dir))
    counts = load_counts(report, batch_id)
    for row in counts:
        log.info("Load counts | batch_id=%s | %s: inserted %d, updated %d, skipped %d, rejected %d",
                 batch_id, row["table"], row["inserted"], row["updated"], row["skipped"],
                 row["rejected"])
    log.info("Load done | batch_id=%s | new customers %d | %.1f s | cleaning rejected %d rows",
             batch_id, report["customers"]["new"], report["seconds"], int(clean_counts["rejected"].sum()))
    record_post_load(engine, batch_id, "retrain_and_log", "pending",
                     "data committed; retraining and MLflow logging not yet recorded")
    return report, counts


def rds_counts(engine, batch_id):
    """Counts stored in RDS for one batch, plus the labelled_orders view for that batch."""
    with engine.connect() as connection:
        def query(sql):
            return connection.execute(text(sql), {"b": batch_id}).scalar()
        counts = {
            "customer_snapshots": query("SELECT COUNT(*) FROM customer_snapshots WHERE batch_id = :b"),
            "customers_first_seen": query("SELECT COUNT(*) FROM customers WHERE first_batch_id = :b"),
            "orders": query("SELECT COUNT(*) FROM orders WHERE batch_id = :b"),
            "labels": query("SELECT COUNT(*) FROM labels WHERE batch_id = :b"),
            "labels_without_snapshot": query(
                "SELECT COUNT(*) FROM labels WHERE batch_id = :b AND snapshot_batch_id IS NULL"),
            "labelled_orders": query("SELECT COUNT(*) FROM labelled_orders WHERE order_batch_id = :b"),
            "fraud_orders": query(
                "SELECT COALESCE(SUM(is_fraud), 0) FROM labelled_orders WHERE order_batch_id = :b"),
        }
        counts = {name: int(value or 0) for name, value in counts.items()}
        counts["status"] = query("SELECT status FROM batch_runs WHERE batch_id = :b")
        return counts


def main():
    parser = argparse.ArgumentParser(description="Clean one batch and load it into RDS.")
    parser.add_argument("--data-dir", default="data/raw")
    parser.add_argument("--suffix", default="base")
    parser.add_argument("--batch-id", help="defaults to the suffix")
    parser.add_argument("--incoming", action="store_true",
                        help="new batch (PBI-31): validate + clean first, files are <file>_<batch-id>.csv")
    args = parser.parse_args()
    batch_id = args.batch_id or args.suffix

    engine = engine_from_settings()
    if args.incoming:
        logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
        try:
            load_new_batch(engine, args.data_dir, batch_id, out_dir="data/processed/batches")
            print("RDS counts:", rds_counts(engine, batch_id))
            print("Batch state:", batch_state(engine, batch_id))
        except FatalBatchError as error:
            log.error("Batch stopped before any RDS write | batch_id=%s | %s", batch_id, error)
            raise SystemExit(1)
        finally:
            engine.dispose()
        return

    cleaned = clean_batch(load_batch(args.data_dir, args.suffix))
    try:
        report = load_cleaned_batch(engine, cleaned, batch_id,
                                    source=f"{args.data_dir}/*_{args.suffix}.csv")
        print("Load report:")
        for table, counts in report.items():
            print(f"  {table}: {counts}")
        print("RDS counts:", rds_counts(engine, batch_id))
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()

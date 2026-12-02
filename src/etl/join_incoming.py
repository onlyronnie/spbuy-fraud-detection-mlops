"""PBI-30: join one cleaned incoming batch and build its model inputs, fitting nothing.

Runs after PBI-29 (validate + clean) and before PBI-31 (load):
  1. join through labels with the PBI-05 function (decision D-01 keys)  -> join_labelled_orders()
       orders <-> labels    on (country_code, order_id)
       labels <-> customers on (country_code, customer_id)
  2. list orphan and conflicting references with their keys            -> references()
  3. take the cleaned business columns RDS stores (PBI-11 loader list) -> business_tables()
  4. build the PBI-06 inputs for the labelled orders                   -> model_inputs()
     Nothing is fitted here: no scaler, encoder, imputer or learned category list. Each
     row's inputs come from that row alone, so they cannot depend on which other rows
     arrived in the batch. Fitted transforms stay inside model training, after the split
     (PBI-06, PBI-18).
  5. check every step's counts add up, and stop the batch if they don't -> reconcile_join()

Orphans stay in the business tables (RDS stores them, PBI-02 orphan rule) but are not in the
labelled orders or the inputs. A label whose customer is not in this batch's customers file is
reported here; when RDS loads it, PBI-11 links it to that customer's latest earlier snapshot if
one exists, so the labelled_orders view stays the final word on training rows (PBI-32).

Usage (from the repo root):
    python -m src.etl.join_incoming --data-dir data/incoming/<execution-id> --batch-id <batch-id>
"""
import argparse
import hashlib
import logging
import sys
from dataclasses import dataclass
from pathlib import Path

import pandas as pd

from src.data.clean import FatalBatchError
from src.data.join import CUSTOMER_KEY, ORDER_KEY, JoinError, join_labelled_orders
from src.db.load import COLUMNS as RDS_COLUMNS
from src.etl.clean_incoming import ReconciliationError, clean_incoming
from src.ml.features import FEATURE_COLUMNS, build_features

log = logging.getLogger("spbuy.etl")

SOURCE_FILE = {"orders": "orders", "labels": "labels", "customer_snapshots": "customers"}
REFERENCE_COLUMNS = ["batch_id", "kind", "file", "country_code", "order_id", "customer_id", "reason"]
# Model input columns: the order key first, then the five PBI-06 inputs.
# country_code is both part of the key and one of the inputs, so it appears once.
INPUT_COLUMNS = [*ORDER_KEY, *[c for c in FEATURE_COLUMNS if c not in ORDER_KEY]]

# Which file each PBI-05 orphan reason is compared against, and on which key.
ORPHAN_CHECKS = {
    "order has no label": ("labels", ORDER_KEY),
    "label has no order": ("orders", ORDER_KEY),
    "label has no customer": ("customers", CUSTOMER_KEY),
    "labelled order has no customer": ("customers", CUSTOMER_KEY),
}


@dataclass
class IncomingJoin:
    business: dict             # RDS table -> cleaned business columns (orphans included)
    labelled: pd.DataFrame     # one row per fully matched labelled order (PBI-05)
    inputs: pd.DataFrame       # order key + PBI-06 inputs, same rows and order as labelled
    references: pd.DataFrame   # orphan and conflicting references, with keys and reason
    report: pd.DataFrame       # join counts per check
    reconciliation: pd.DataFrame
    fingerprint: str           # same batch content -> same value, whatever the row order


def references(cleaned, joined, batch_id):
    """Orphan and conflicting references for one batch, one row per key.

    orphan:   no match on the composite key (kept in RDS, not trained on).
    conflict: the ID exists in the other file under another country (never matched by ID
              alone, decision D-01), or the cleaner rejected a key that appeared twice with
              different values (PBI-04 key.conflicting_duplicate).
    """
    rows = joined.unmatched.reindex(columns=["file", *REFERENCE_COLUMNS[3:]]).copy()
    rows["kind"] = "orphan"
    for reason, (other_name, key) in ORPHAN_CHECKS.items():
        other_ids = getattr(cleaned, other_name)[key[-1]]
        clash = rows["reason"].eq(reason) & rows[key[-1]].isin(other_ids)
        rows.loc[clash, "kind"] = "conflict"
        rows.loc[clash, "reason"] = reason + f"; same {key[-1]} is in {other_name} under another country"

    rejected = cleaned.rejected
    duplicates = rejected[rejected["reason"].astype("string").str.startswith("conflicting duplicate key")
                          .fillna(False)]
    duplicates = duplicates.reindex(columns=["file", *REFERENCE_COLUMNS[3:]]).assign(kind="conflict")

    parts = [frame for frame in (rows, duplicates) if not frame.empty]
    out = pd.concat(parts, ignore_index=True) if parts else rows
    return out.assign(batch_id=batch_id)[REFERENCE_COLUMNS]


def business_tables(cleaned):
    """The cleaned columns RDS stores, per table, orphans included. Stops if any is missing."""
    tables = {}
    for table, columns in RDS_COLUMNS.items():
        frame = getattr(cleaned, SOURCE_FILE[table])
        missing = [c for c in columns if c not in frame.columns]
        if missing:
            raise FatalBatchError(f"{SOURCE_FILE[table]} is missing columns RDS needs: {missing}")
        tables[table] = frame[columns]
    return tables


def model_inputs(labelled):
    """Order key plus the five PBI-06 inputs. build_features fits nothing and never returns
    labels, refunds, customer snapshot fields or any column outside FEATURE_COLUMNS."""
    features = build_features(labelled)
    if list(features.columns) != list(FEATURE_COLUMNS):
        raise FatalBatchError(f"Unexpected model input columns {list(features.columns)}")
    inputs = features.copy()
    inputs.insert(0, "order_id", labelled["order_id"])
    return inputs[INPUT_COLUMNS]


def reconcile_join(cleaned, joined, tables, inputs, batch_id):
    """Every join step's counts, with what explains each difference.
    Raises ReconciliationError if any check does not add up."""
    r = dict(zip(joined.report["check"], joined.report["rows"]))
    keys = lambda frame: frame[ORDER_KEY].astype("string").reset_index(drop=True)
    same_rows = keys(inputs).equals(keys(joined.data))
    checks = [
        ("orders joined to labels", r["orders_in"],
         r["order_label_matches"] + r["orders_without_labels"],
         "cleaned orders = orders with a label + orders without a label (orphans)"),
        ("labels joined to orders", r["labels_in"],
         r["order_label_matches"] + r["labels_without_orders"],
         "cleaned labels = labels with an order + labels without an order (orphans)"),
        ("labelled orders joined to customers", r["order_label_matches"],
         r["labelled_orders_out"] + r["labelled_orders_without_customer"],
         "order-label matches = labelled orders + matches whose customer is not in this batch"),
        ("model input rows", r["labelled_orders_out"], len(inputs) if same_rows else -1,
         "one input row per labelled order, same keys in the same order"),
    ]
    for table, frame in tables.items():
        source = SOURCE_FILE[table]
        checks.append((f"RDS {table} rows", len(getattr(cleaned, source)), len(frame),
                       f"every cleaned {source} row is stored, orphans included"))

    result = pd.DataFrame(checks, columns=["check", "expected", "actual", "explanation"])
    result.insert(0, "batch_id", batch_id)
    result["ok"] = result["expected"].eq(result["actual"])
    failed = result[~result["ok"]]
    if not failed.empty:
        detail = "; ".join(f"{row.check}: expected {row.expected}, got {row.actual}"
                           for row in failed.itertuples())
        raise ReconciliationError(f"Batch {batch_id} join counts do not add up: {detail}")
    return result


def fingerprint(labelled, inputs):
    """Short hash of what this batch adds to training: the inputs plus the label.
    Rows are sorted by key first, so the same records in any file order give the same value."""
    frame = inputs.assign(is_fraud=labelled["is_fraud"].to_numpy())
    frame = frame.sort_values(ORDER_KEY).reset_index(drop=True)
    digest = hashlib.sha256(",".join(frame.columns).encode())
    digest.update(pd.util.hash_pandas_object(frame, index=False).to_numpy().tobytes())
    return digest.hexdigest()[:12]


def join_incoming(cleaned, batch_id, out_dir=None):
    """Join a cleaned batch (PBI-29 CleanResult), build its inputs and reconcile the counts.
    Raises FatalBatchError if the batch cannot be joined, ReconciliationError if counts are off."""
    try:
        joined = join_labelled_orders(cleaned.customers, cleaned.orders, cleaned.labels)
    except JoinError as error:
        raise FatalBatchError(f"Batch {batch_id} cannot be joined: {error}") from error

    refs = references(cleaned, joined, batch_id)
    tables = business_tables(cleaned)
    inputs = model_inputs(joined.data)
    reconciliation = reconcile_join(cleaned, joined, tables, inputs, batch_id)
    stamp = fingerprint(joined.data, inputs)
    report = joined.report.assign(batch_id=batch_id)[["batch_id", "check", "rows"]]

    r = dict(zip(report["check"], report["rows"]))
    log.info("Join counts | batch_id=%s | orders %d, labels %d, customers %d -> labelled orders %d "
             "(fraud %d)", batch_id, r["orders_in"], r["labels_in"], r["customers_in"],
             r["labelled_orders_out"], r["fraud_orders_out"])
    for (kind, file, reason), group in refs.groupby(["kind", "file", "reason"], sort=False):
        log.info("Join %s | batch_id=%s | %s: %s: %d", kind, batch_id, file, reason,
                 len(group))
    if refs.empty:
        log.info("Join references | batch_id=%s | no orphan or conflicting references", batch_id)
    log.info("Join inputs | batch_id=%s | %d rows | %s | nothing fitted | fingerprint=%s",
             batch_id, len(inputs), ", ".join(FEATURE_COLUMNS), stamp)
    log.info("Join reconciliation | batch_id=%s | all %d checks add up", batch_id, len(reconciliation))

    if out_dir is not None:
        folder = Path(out_dir) / batch_id
        folder.mkdir(parents=True, exist_ok=True)
        report.to_csv(folder / "join_report.csv", index=False)
        refs.to_csv(folder / "join_references.csv", index=False)
        reconciliation.to_csv(folder / "join_reconciliation.csv", index=False)
        inputs.assign(batch_id=batch_id).to_csv(folder / "model_inputs.csv", index=False)
        log.info("Join log saved | batch_id=%s | %s", batch_id, folder)
    return IncomingJoin(tables, joined.data, inputs, refs, report, reconciliation, stamp)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Clean, join and reconcile one incoming batch (PBI-29 + PBI-30).")
    parser.add_argument("--data-dir", required=True, help="folder with <file>_<batch-id>.csv")
    parser.add_argument("--batch-id", required=True)
    parser.add_argument("--out-dir", default="data/processed/batches",
                        help="batch logs go to <out-dir>/<batch-id>/ (Git-ignored)")
    args = parser.parse_args(argv)

    if not log.handlers:
        handler = logging.StreamHandler(sys.stdout)
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s", "%Y-%m-%d %H:%M:%S"))
        log.addHandler(handler)
    log.setLevel(logging.INFO)
    try:
        cleaned, _, _ = clean_incoming(args.data_dir, args.batch_id, args.out_dir)
        join_incoming(cleaned, args.batch_id, args.out_dir)
    except FatalBatchError as error:
        log.error("Batch stopped | batch_id=%s | %s", args.batch_id, error)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""PBI-05: build one verified labelled-order dataset.

Follows decision D-01 (docs/decisions.md):
  orders <-> labels    on (country_code, order_id)     one-to-one
  labels <-> customers on (country_code, customer_id)  many-to-one

Input is the output of src.data.clean.clean_batch (country_code already
trimmed and upper-cased, is_fraud already 0/1). Only fully matched rows are
kept. Unmatched rows are counted and listed, never guessed or invented.
"""

from dataclasses import dataclass
import argparse
from pathlib import Path

import pandas as pd

from src.data.clean import clean_batch, load_batch
from src.data.quality import KEYS

ORDER_KEY = KEYS["orders"]                       # country_code, order_id
CUSTOMER_KEY = KEYS["customers"]                 # country_code, customer_id
LABEL_COLUMNS = ["country_code", "order_id", "customer_id", "is_fraud"]


class JoinError(ValueError):
    """The batch cannot be joined safely (duplicate keys or invalid labels)."""


@dataclass
class JoinResult:
    data: pd.DataFrame        # one row per fully matched labelled order
    unmatched: pd.DataFrame   # rows left out, with the reason
    report: pd.DataFrame      # counts for the reconciliation report


def _check_unique(frame, key, name):
    duplicated = frame.duplicated(subset=key, keep=False)
    if duplicated.any():
        raise JoinError(f"{name}: {int(duplicated.sum())} rows share a key {key}; "
                        "clean the batch first (PBI-04)")


def _check_labels(labels):
    if labels["customer_id"].isna().any():
        raise JoinError("labels: blank customer_id; clean the batch first (PBI-04)")
    if not labels["is_fraud"].isin([0, 1]).all():
        raise JoinError("labels: is_fraud must be 0 or 1")


def _unmatched(left, right, key, name, reason):
    """Rows of left whose key is not in right."""
    found = pd.MultiIndex.from_frame(left[key]).isin(pd.MultiIndex.from_frame(right[key]))
    rows = left.loc[~found, key].copy()
    rows.insert(0, "file", name)
    rows["reason"] = reason
    return rows


def join_labelled_orders(customers, orders, labels):
    """Join cleaned orders, labels and customers into one labelled-order table."""
    _check_unique(orders, ORDER_KEY, "orders")
    _check_unique(labels, ORDER_KEY, "labels")
    _check_unique(customers, CUSTOMER_KEY, "customers")
    _check_labels(labels)

    # Customer flag columns share names with order flags; keep both, clearly named.
    shared = (set(customers.columns) & set(orders.columns)) - set(CUSTOMER_KEY)
    customers = customers.rename(columns={c: f"customer_{c}" for c in shared})

    order_labels = orders.merge(labels[LABEL_COLUMNS], on=ORDER_KEY, how="inner",
                                validate="one_to_one")
    data = order_labels.merge(customers, on=CUSTOMER_KEY, how="inner",
                              validate="many_to_one")

    # One row per labelled order, and labels still 0/1.
    if data.duplicated(subset=ORDER_KEY).any():
        raise JoinError("joined data has more than one row for an order")
    data["is_fraud"] = data["is_fraud"].astype("int8")

    unmatched = pd.concat([
        _unmatched(orders, labels, ORDER_KEY, "orders", "order has no label"),
        _unmatched(labels, orders, ORDER_KEY, "labels", "label has no order"),
        _unmatched(labels, customers, CUSTOMER_KEY, "labels", "label has no customer"),
        _unmatched(order_labels, customers, CUSTOMER_KEY, "orders",
                   "labelled order has no customer"),
    ], ignore_index=True)

    counts = {
        "orders_in": len(orders),
        "labels_in": len(labels),
        "customers_in": len(customers),
        "orders_without_labels": int((unmatched["reason"] == "order has no label").sum()),
        "labels_without_orders": int((unmatched["reason"] == "label has no order").sum()),
        "labels_without_customers": int((unmatched["reason"] == "label has no customer").sum()),
        "order_label_matches": len(order_labels),
        "labelled_orders_without_customer": len(order_labels) - len(data),
        "labelled_orders_out": len(data),
        "fraud_orders_out": int(data["is_fraud"].sum()),
    }
    report = pd.DataFrame(list(counts.items()), columns=["check", "rows"])
    return JoinResult(data, unmatched, report)


def main():
    parser = argparse.ArgumentParser(description="Clean and join one batch into labelled orders.")
    parser.add_argument("--data-dir", default="data/raw")
    parser.add_argument("--suffix", default="base", help="file suffix, e.g. base or practice_valid")
    parser.add_argument("--out", help="optional folder for labelled_orders.csv and the report")
    args = parser.parse_args()

    cleaned = clean_batch(load_batch(args.data_dir, args.suffix))
    result = join_labelled_orders(cleaned.customers, cleaned.orders, cleaned.labels)
    print(result.report.to_string(index=False))
    if args.out:
        out = Path(args.out)
        out.mkdir(parents=True, exist_ok=True)
        result.data.to_csv(out / "labelled_orders.csv", index=False)
        result.unmatched.to_csv(out / "unmatched.csv", index=False)
        result.report.to_csv(out / "join_report.csv", index=False)
        print(f"\nSaved labelled orders and report to {out}/")


if __name__ == "__main__":
    main()

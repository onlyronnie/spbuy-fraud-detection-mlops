"""Shared cleaning rules for PBI-04.

Implements the approved decision register in docs/cleaning_rules.md (PBI-02,
approved by Veron on 2026-11-18). The same functions clean the historical base
files and every new batch (PBI-29). Nothing is resampled, imputed or invented:
values that cannot be repaired become missing and are flagged, rows with
unusable keys or labels are rejected with a reason, and a schema problem stops
the whole batch.
"""

from dataclasses import dataclass
from pathlib import Path
import argparse

import pandas as pd

from src.data.quality import COLUMNS, KEYS, NUMERIC, blank


KNOWN_COLLECT = {"delivery", "pickup"}
MOBILE_TRUE = {"true", "yes", "y", "1"}
MOBILE_FALSE = {"false", "no", "n", "0"}
ORDER_DATE_FORMATS = ("%Y/%m/%d", "%Y-%m-%d", "%Y/%b/%d")
FIRST_ORDER_FORMATS = ("%Y-%m-%d %H:%M:%S",)
LABEL_VALUES = {"0": 0, "1": 1}
FLAGS = {
    "customers": ["flag_mobile_unrecognised", "flag_invalid_first_order_datetime",
                  "flag_invalid_number", "flag_negative_number"],
    "orders": ["flag_collect_unknown", "flag_invalid_order_date", "flag_invalid_number",
               "flag_negative_number", "flag_refund_exceeds_order", "flag_order_before_customer"],
    "labels": [],
}


class FatalBatchError(ValueError):
    """The batch cannot be cleaned safely (for example, a required column is missing)."""


@dataclass
class CleanResult:
    customers: pd.DataFrame
    orders: pd.DataFrame
    labels: pd.DataFrame
    rejected: pd.DataFrame
    log: pd.DataFrame

    def summary(self):
        """Input, rejected, dropped and retained row counts per file."""
        rows = []
        for name in COLUMNS:
            part = self.log[self.log["file"].eq(name)]
            total = lambda action: int(part.loc[part["action"].eq(action), "rows"].sum())
            rows.append({"file": name, "input_rows": total("input"),
                         "rejected_rows": total("rejected"), "dropped_rows": total("dropped"),
                         "retained_rows": len(getattr(self, name))})
        return pd.DataFrame(rows)


class _Log:
    def __init__(self):
        self.rows = []

    def add(self, file, rule, action, rows, reason):
        self.rows.append({"file": file, "rule": rule, "action": action,
                          "rows": int(rows), "reason": reason})

    def frame(self):
        return pd.DataFrame(self.rows, columns=["file", "rule", "action", "rows", "reason"])


def _text(values):
    """Trimmed text with blank cells turned into missing values."""
    text = values.astype("string").str.strip()
    return text.mask(blank(text))


def _changed(before, after):
    """Rows where a non-missing value was altered by a rule."""
    return (before.notna() & after.notna() & before.ne(after)).fillna(False)


def parse_with_formats(values, formats):
    """Parse dates with explicit formats only; return (parsed, invalid_mask)."""
    text = _text(values)
    parsed = pd.Series(pd.NaT, index=values.index, dtype="datetime64[ns]")
    for fmt in formats:
        attempt = pd.to_datetime(text, format=fmt, errors="coerce")
        parsed = parsed.where(parsed.notna(), attempt)
    invalid = (text.notna() & parsed.isna()).fillna(False)
    return parsed, invalid


def check_schema(frames):
    """Stop the batch if any file or required column is missing."""
    problems = []
    for name, required in COLUMNS.items():
        if name not in frames:
            problems.append(f"{name}: file missing")
            continue
        missing = [c for c in required if c not in frames[name].columns]
        if missing:
            problems.append(f"{name}: missing columns {missing}")
    if problems:
        raise FatalBatchError("Batch rejected — " + "; ".join(problems))


def _reject_rows(frame, mask, file, reason, rejected, log, rule):
    """Move rows matching mask to the rejected list, with their CSV row number."""
    count = int(mask.sum())
    log.add(file, rule, "rejected", count, reason)
    if count:
        out = frame.loc[mask, KEYS[file]].copy()
        out.insert(0, "csv_row", frame.index[mask] + 2)
        out.insert(0, "file", file)
        out["reason"] = reason
        rejected.append(out)
    return frame.loc[~mask]


def _blank_keys(frame, file, rejected, log):
    """Reject rows whose key is blank; an ID is never invented."""
    key = KEYS[file]
    return _reject_rows(frame, frame[key].isna().any(axis=1), file,
                        "blank key: " + " + ".join(key), rejected, log, "key.blank")


def _duplicate_keys(frame, file, rejected, log):
    """After all values are cleaned: drop exact duplicate copies, reject conflicting duplicate keys.

    Runs last so copies that differ only in formatting (e.g. "Delivery" vs "delivery ")
    count as the same record instead of a conflict.
    """
    key = KEYS[file]
    exact = frame.duplicated(keep="first")
    log.add(file, "key.exact_duplicate", "dropped", exact.sum(),
            "exact duplicate row after cleaning; first copy kept")
    frame = frame.loc[~exact]
    conflict = frame.duplicated(subset=key, keep=False)
    return _reject_rows(frame, conflict, file,
                        "conflicting duplicate key: same key, different values",
                        rejected, log, "key.conflicting_duplicate")


def _numbers(frame, columns, file, log):
    invalid_any = pd.Series(False, index=frame.index)
    negative_any = pd.Series(False, index=frame.index)
    for col in columns:
        text = _text(frame[col])
        number = pd.to_numeric(text, errors="coerce")
        invalid = (text.notna() & number.isna()).fillna(False)
        negative = number.lt(0).fillna(False)
        log.add(file, f"{col}.invalid_number", "flagged", invalid.sum(),
                "not a number; set missing")
        log.add(file, f"{col}.negative", "flagged", negative.sum(),
                "negative value; kept and flagged")
        frame[col] = number
        invalid_any |= invalid
        negative_any |= negative
    frame["flag_invalid_number"] = invalid_any.astype(bool)
    frame["flag_negative_number"] = negative_any.astype(bool)
    return frame


def _ids(frame, columns, file, log):
    """Trim outer spaces from ID columns so whitespace cannot break joins; IDs are otherwise unchanged."""
    for col in columns:
        before = frame[col].astype("string")
        after = _text(frame[col])
        log.add(file, f"{col}.trim", "changed", _changed(before, after).sum(),
                "outer spaces removed from ID; ID otherwise unchanged")
        frame[col] = after
    return frame


def _country(frame, file, log):
    before = frame["country_code"].astype("string")
    after = _text(frame["country_code"]).str.upper()
    log.add(file, "country_code.trim_upper", "changed", _changed(before, after).sum(),
            "trim + upper-case (D-01)")
    frame["country_code"] = after
    return frame


def clean_customers(raw, rejected, log):
    frame = raw[COLUMNS["customers"]].copy()
    log.add("customers", "input", "input", len(frame), "rows received")
    frame = _country(frame, "customers", log)
    frame = _ids(frame, ["customer_id"], "customers", log)
    frame = _blank_keys(frame, "customers", rejected, log)

    token = _text(frame["mobile_verified"]).str.lower()
    mobile = pd.Series(pd.NA, index=frame.index, dtype="boolean")
    mobile[token.isin(MOBILE_TRUE).fillna(False)] = True
    mobile[token.isin(MOBILE_FALSE).fillna(False)] = False
    unrecognised = mobile.isna()
    log.add("customers", "mobile_verified.map", "changed",
            _changed(frame["mobile_verified"].astype("string"),
                     mobile.astype("string").str.replace("<NA>", "", regex=False)).sum(),
            "true/yes/y/1 -> True; false/no/n/0 -> False")
    log.add("customers", "mobile_verified.unrecognised", "flagged", unrecognised.sum(),
            "unrecognised or missing; set missing")
    frame["mobile_verified"] = mobile
    frame["flag_mobile_unrecognised"] = unrecognised.astype(bool)

    frame = _numbers(frame, NUMERIC["customers"], "customers", log)

    parsed, invalid = parse_with_formats(frame["first_order_datetime"], FIRST_ORDER_FORMATS)
    log.add("customers", "first_order_datetime.missing", "retained",
            (parsed.isna() & ~invalid).sum(), "missing date kept missing (no imputation)")
    log.add("customers", "first_order_datetime.invalid", "flagged", invalid.sum(),
            "unrecognised date format; set missing")
    frame["first_order_datetime"] = parsed
    frame["flag_invalid_first_order_datetime"] = invalid
    frame = _duplicate_keys(frame, "customers", rejected, log)
    log.add("customers", "output", "retained", len(frame), "rows retained")
    return frame


def clean_orders(raw, rejected, log):
    frame = raw[COLUMNS["orders"]].copy()
    log.add("orders", "input", "input", len(frame), "rows received")
    frame = _country(frame, "orders", log)
    frame = _ids(frame, ["order_id"], "orders", log)
    frame = _blank_keys(frame, "orders", rejected, log)

    before = frame["collect_type"].astype("string")
    collect = _text(frame["collect_type"]).str.lower()
    unknown = ~collect.isin(KNOWN_COLLECT).fillna(False)
    collect = collect.where(~unknown, "unknown")
    log.add("orders", "collect_type.trim_lower", "changed", _changed(before, collect).sum(),
            "trim + lower-case")
    log.add("orders", "collect_type.unknown", "flagged", unknown.sum(),
            "not delivery/pickup; set unknown")
    frame["collect_type"] = collect
    frame["flag_collect_unknown"] = unknown

    before = frame["payment_method"].astype("string")
    payment = _text(frame["payment_method"]).str.lower()
    missing = payment.isna()
    log.add("orders", "payment_method.trim_lower", "changed", _changed(before, payment).sum(),
            "trim + lower-case; providers kept separate")
    log.add("orders", "payment_method.missing", "changed", missing.sum(),
            "missing payment method set to unknown")
    frame["payment_method"] = payment.fillna("unknown")

    frame = _numbers(frame, NUMERIC["orders"], "orders", log)
    log.add("orders", "num_items_ordered.missing", "retained",
            frame["num_items_ordered"].isna().sum(), "missing count kept missing (no imputation)")
    refund = (frame["refund_value"] > frame["order_value"]).fillna(False)
    log.add("orders", "refund_value.exceeds_order_value", "flagged", refund.sum(),
            "refund above order value; kept and flagged")
    frame["flag_refund_exceeds_order"] = refund

    parsed, invalid = parse_with_formats(frame["order_date"], ORDER_DATE_FORMATS)
    log.add("orders", "order_date.invalid", "flagged", invalid.sum(),
            "unrecognised date format; set missing")
    frame["order_date"] = parsed
    frame["flag_invalid_order_date"] = invalid
    frame = _duplicate_keys(frame, "orders", rejected, log)
    log.add("orders", "output", "retained", len(frame), "rows retained")
    return frame


def clean_labels(raw, rejected, log):
    frame = raw[COLUMNS["labels"]].copy()
    log.add("labels", "input", "input", len(frame), "rows received")
    frame = _country(frame, "labels", log)
    frame = _ids(frame, ["order_id", "customer_id"], "labels", log)
    frame = _blank_keys(frame, "labels", rejected, log)
    frame = _reject_rows(frame, frame["customer_id"].isna(), "labels",
                         "blank customer_id: label cannot be linked", rejected, log,
                         "labels.blank_customer_id")
    label = _text(frame["is_fraud"])
    frame = _reject_rows(frame, ~label.isin(LABEL_VALUES).fillna(False), "labels",
                         "is_fraud not 0/1: label never invented", rejected, log,
                         "labels.invalid_is_fraud")
    frame["is_fraud"] = _text(frame["is_fraud"]).map(LABEL_VALUES).astype("int8")
    frame = _duplicate_keys(frame, "labels", rejected, log)
    log.add("labels", "output", "retained", len(frame), "rows retained")
    return frame


def _missing_keys(left, right, columns):
    """Rows of left whose composite key is not in right."""
    found = pd.MultiIndex.from_frame(left[columns]).isin(pd.MultiIndex.from_frame(right[columns]))
    return pd.Series(~found, index=left.index)


def join_checks(customers, orders, labels, log):
    """Cross-file rules from the PBI-02 register, applied to the cleaned files.

    Orphans are counted and reported with the D-01 composite keys and kept in the
    cleaned files; PBI-05's join excludes them from the labelled training data.
    order_before_customer compares calendar days (order dates have no time), keeps
    the order and flags it so derived tenure can be left missing (PBI-06).
    """
    order_key, customer_key = KEYS["orders"], KEYS["customers"]
    for left_name, left, right, columns, rule in [
            ("orders", orders, labels, order_key, "joins.orders_without_labels"),
            ("labels", labels, orders, order_key, "joins.labels_without_orders"),
            ("labels", labels, customers, customer_key, "joins.labels_without_customers")]:
        orphan = _missing_keys(left, right, columns)
        other_country = orphan & left[columns[-1]].isin(right[columns[-1]])
        log.add(left_name, rule, "reported", orphan.sum(),
                "no match on composite key; kept, excluded from labelled training (PBI-05)")
        log.add(left_name, f"{rule}.country_mismatch", "reported", other_country.sum(),
                "ID exists under another country; no ID-only match")

    linked = (orders[[*order_key, "order_date"]].rename_axis("row").reset_index()
              .merge(labels[[*order_key, "customer_id"]], on=order_key, validate="one_to_one")
              .merge(customers[[*customer_key, "first_order_datetime"]], on=customer_key,
                     validate="many_to_one"))
    before = linked["order_date"].dt.normalize() < linked["first_order_datetime"].dt.normalize()
    flagged = pd.Index(linked.loc[before.fillna(False), "row"])
    orders = orders.copy()
    orders["flag_order_before_customer"] = orders.index.isin(flagged)
    log.add("orders", "joins.order_before_customer", "flagged", len(flagged),
            "order day before customer's first-order day; kept, tenure left missing (PBI-06)")
    return orders


def clean_batch(frames):
    """Clean one batch of customers, orders and labels with the approved rules."""
    check_schema(frames)
    rejected, log = [], _Log()
    customers = clean_customers(frames["customers"], rejected, log)
    orders = clean_orders(frames["orders"], rejected, log)
    labels = clean_labels(frames["labels"], rejected, log)
    orders = join_checks(customers, orders, labels, log)
    columns = ["file", "csv_row", "country_code", "customer_id", "order_id", "reason"]
    rejected_frame = (pd.concat(rejected, ignore_index=True).reindex(columns=columns)
                      if rejected else pd.DataFrame(columns=columns))
    return CleanResult(customers, orders, labels, rejected_frame, log.frame())


def load_batch(data_dir, suffix="base"):
    """Read customers_<suffix>.csv, orders_<suffix>.csv and labels_<suffix>.csv as text."""
    frames = {}
    for name in COLUMNS:
        path = Path(data_dir) / f"{name}_{suffix}.csv"
        if not path.is_file():
            raise FatalBatchError(f"Batch rejected — missing file {path}")
        frames[name] = pd.read_csv(path, dtype="string", keep_default_na=False)
    return frames


def main():
    parser = argparse.ArgumentParser(description="Clean one customers/orders/labels batch.")
    parser.add_argument("--data-dir", default="data/raw")
    parser.add_argument("--suffix", default="base", help="file suffix, e.g. base or practice_valid")
    parser.add_argument("--out", help="optional folder for cleaned CSVs and the log (keep under data/processed/)")
    args = parser.parse_args()

    result = clean_batch(load_batch(args.data_dir, args.suffix))
    with pd.option_context("display.max_rows", None, "display.width", 200):
        print(result.summary().to_string(index=False))
        print()
        print(result.log[result.log["rows"].gt(0)].to_string(index=False))
    if args.out:
        out = Path(args.out)
        out.mkdir(parents=True, exist_ok=True)
        for name in COLUMNS:
            getattr(result, name).to_csv(out / f"{name}_clean.csv", index=False)
        result.rejected.to_csv(out / "rejected.csv", index=False)
        result.log.to_csv(out / "clean_log.csv", index=False)
        print(f"\nSaved cleaned files and log to {out}/")


if __name__ == "__main__":
    main()
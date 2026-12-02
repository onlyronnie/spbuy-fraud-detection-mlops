"""PBI-28: validate a new batch before cleaning, RDS or retraining.

Every check gets one status, following the PBI-04 rule list (docs/cleaning_rules.md):

  fatal        the whole batch stops: file missing or unreadable, no data rows,
               required column missing (PBI-01 schema), or no usable key / label
               left in a file. Nothing reaches cleaning, RDS or training.
  reject_rows  only those rows are rejected by PBI-04 cleaning: blank composite key,
               blank label customer_id, is_fraud not 0/1, conflicting duplicate key.
  flag         repairable or reportable; PBI-29 cleaning fixes or keeps it:
               casing/spaces, type, null and date-format problems, unknown country,
               exact duplicates and orphan relationships (D-01 composite keys).
  pass         checked, nothing found.

Nothing is changed here; the report only describes the raw files.

Usage:
    python -m src.data.validate --data-dir tests/fixtures/batches --suffix practice_valid
                                [--out data/processed/validation/practice_valid]
"""

import argparse
import csv
import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from src.data.clean import (FIRST_ORDER_FORMATS, KNOWN_COLLECT, LABEL_VALUES, MOBILE_FALSE,
                            MOBILE_TRUE, ORDER_DATE_FORMATS, FatalBatchError, _Log, clean_customers,
                            clean_labels, clean_orders, parse_with_formats)
from src.data.quality import COLUMNS, KEYS, NUMERIC, blank

# Countries seen in the base data (PBI-01 profile); anything else is flagged, not rejected.
KNOWN_COUNTRIES = {"BD", "MY", "PH", "PK", "TH"}
STATUS_ORDER = ["fatal", "reject_rows", "flag", "pass"]


@dataclass
class ValidationResult:
    batch_id: str
    checks: list = field(default_factory=list)

    @property
    def status(self):
        found = {check["status"] for check in self.checks}
        if "fatal" in found:
            return "fatal"
        return "pass_with_flags" if found & {"reject_rows", "flag"} else "pass"

    @property
    def fatal(self):
        return self.status == "fatal"

    @property
    def stop_reason(self):
        reasons = [f"{c['file']}: {c['detail']}" for c in self.checks if c["status"] == "fatal"]
        return "; ".join(reasons) or None

    def table(self):
        frame = pd.DataFrame(self.checks, columns=["file", "check", "status", "affected", "detail"])
        order = {status: i for i, status in enumerate(STATUS_ORDER)}
        return frame.sort_values("status", key=lambda s: s.map(order), kind="stable")

    def summary(self):
        counts = {status: sum(c["status"] == status for c in self.checks) for status in STATUS_ORDER}
        return {"batch_id": self.batch_id, "status": self.status, "stop_reason": self.stop_reason,
                "checks": counts}


class _Checks:
    def __init__(self, result):
        self.result = result

    def add(self, file, check, status, affected, detail):
        """status is used only if affected > 0; otherwise the check passed."""
        affected = int(affected)
        self.result.checks.append({"file": file, "check": check,
                                   "status": status if affected else "pass",
                                   "affected": affected, "detail": detail})


def _text(values):
    """Stripped text with blanks as missing (same meaning of 'blank' as PBI-02)."""
    return values.astype("string").str.strip().mask(blank(values))


def _keys(frame, file):
    """Composite key columns normalised the way PBI-04 does (trim; country upper-case)."""
    keys = frame[KEYS[file]].apply(_text)
    keys["country_code"] = keys["country_code"].str.upper()
    return keys


# --- T01: fatal checks ------------------------------------------------------------

def read_batch(data_dir, suffix):
    """Read the three raw files as text. Returns (frames, fatal_checks) without raising."""
    frames, problems = {}, []
    for name in COLUMNS:
        path = Path(data_dir) / f"{name}_{suffix}.csv"
        if not path.is_file():
            problems.append((name, "file.missing", f"file missing: {path.name}"))
            continue
        try:
            frame = pd.read_csv(path, dtype="string", keep_default_na=False,
                                encoding="utf-8-sig")
        except pd.errors.EmptyDataError:
            problems.append((name, "file.empty", f"file is empty: {path.name}"))
            continue
        except (pd.errors.ParserError, UnicodeDecodeError, ValueError):
            problems.append((name, "file.unreadable", "not a readable CSV"))
            continue
        # pandas renames a repeated header (is_fraud -> is_fraud.1), so keep the raw one.
        with open(path, encoding="utf-8-sig", newline="") as handle:
            frame.attrs["header"] = [c.strip() for c in next(csv.reader(handle), [])]
        frame.columns = [str(c).strip() for c in frame.columns]
        frames[name] = frame
    return frames, problems


def fatal_checks(frames, checks):
    """File and schema problems that stop the whole batch. Returns True if the batch is fatal."""
    fatal = False
    for name, required in COLUMNS.items():
        frame = frames.get(name)
        if frame is None:
            fatal = True
            continue
        missing = [c for c in required if c not in frame.columns]
        checks.add(name, "schema.missing_columns", "fatal", len(missing),
                   f"missing required columns {missing}" if missing else "all required columns present")
        header = frame.attrs.get("header", list(frame.columns))
        duplicate = sorted({c for c in header if header.count(c) > 1})
        checks.add(name, "schema.duplicate_columns", "fatal", len(duplicate),
                   "column names repeated" if duplicate else "column names unique")
        checks.add(name, "file.no_rows", "fatal", int(len(frame) == 0),
                   "header but no data rows" if len(frame) == 0 else f"{len(frame)} data rows")
        fatal |= bool(missing or duplicate or len(frame) == 0)
    if fatal:
        return True

    for name in COLUMNS:
        usable = _keys(frames[name], name).notna().all(axis=1)
        if name == "labels":
            label = _text(frames[name]["is_fraud"])
            usable &= label.isin(LABEL_VALUES).fillna(False)
            usable &= _text(frames[name]["customer_id"]).notna()
            detail = "no row has a usable key, customer_id and is_fraud 0/1"
        else:
            detail = "no row has a usable composite key " + " + ".join(KEYS[name])
        none_left = int(not usable.any())
        checks.add(name, "rows.none_usable", "fatal", none_left,
                   detail if none_left else f"{int(usable.sum())} rows usable")
        fatal |= bool(none_left)
    return fatal


# --- PBI-04 row rejections (reported here, applied by cleaning) ------------------

CLEANERS = {"customers": clean_customers, "orders": clean_orders, "labels": clean_labels}
ROW_RULES = [  # (cleaner rule = check name, status, detail, files)
    ("key.blank", "reject_rows", "blank {keys}; row rejected, ID never invented", COLUMNS),
    ("labels.blank_customer_id", "reject_rows", "label cannot be linked to a customer; rejected",
     ["labels"]),
    ("labels.invalid_is_fraud", "reject_rows", "is_fraud not 0/1; rejected, label never invented",
     ["labels"]),
    ("key.conflicting_duplicate", "reject_rows",
     "same key with different values after cleaning; all copies rejected", COLUMNS),
    ("key.exact_duplicate", "flag",
     "same record after cleaning (incl. casing/format-only copies); extra copies dropped", COLUMNS),
]


def row_rejections(frames, checks):
    """Report the rows PBI-04 will reject or drop. Returns, per file, the mask of rows that stay.

    The counts come from running the PBI-04 cleaner itself on a copy of each file, so the
    report can never disagree with what is loaded. In particular, duplicates are compared
    after cleaning: copies that differ only in formatting ("Delivery" vs "DELIVERY") are one
    record, not a conflict. The raw frames are not changed.
    """
    kept = {}
    for name in COLUMNS:
        log = _Log()
        cleaned = CLEANERS[name](frames[name], [], log)
        rows = log.frame().query("file == @name").groupby("rule")["rows"].sum()
        for rule, status, detail, files in ROW_RULES:
            if name in files:
                checks.add(name, rule, status, rows.get(rule, 0),
                           detail.format(keys=" + ".join(KEYS[name])))
        kept[name] = pd.Series(frames[name].index.isin(cleaned.index), index=frames[name].index)
    return kept


# --- T02: recoverable issues and relationships -----------------------------------

def recoverable_flags(frames, checks):
    for name in COLUMNS:
        frame = frames[name]
        raw_country = frame["country_code"].astype("string")
        country = _text(raw_country).str.upper()
        checks.add(name, "country_code.format", "flag",
                   (country.notna() & raw_country.ne(country)).fillna(False).sum(),
                   "lower-case or spaces; trim + upper-case in cleaning")
        unknown = sorted(country.dropna()[~country.dropna().isin(KNOWN_COUNTRIES)].unique())
        checks.add(name, "country_code.unknown", "flag",
                   country.notna().sum() - country.isin(KNOWN_COUNTRIES).sum(),
                   f"not one of {sorted(KNOWN_COUNTRIES)}: {unknown[:10]}; kept, reported")
        for column in [c for c in COLUMNS[name] if c.endswith("_id")]:
            raw = frame[column].astype("string")
            checks.add(name, f"{column}.spaces", "flag",
                       (~blank(raw) & raw.ne(raw.str.strip())).fillna(False).sum(),
                       "outer spaces in ID; trimmed in cleaning")
        for column in NUMERIC.get(name, []):
            text = _text(frame[column])
            number = pd.to_numeric(text, errors="coerce")
            checks.add(name, f"{column}.invalid_number", "flag",
                       (text.notna() & number.isna()).sum(), "not a number; set missing + flagged")
            checks.add(name, f"{column}.negative", "flag", number.lt(0).fillna(False).sum(),
                       "negative value; kept + flagged")
            checks.add(name, f"{column}.missing", "flag", text.isna().sum(),
                       "blank; kept missing, never imputed")

    customers = frames["customers"]
    token = _text(customers["mobile_verified"]).str.lower()
    canonical = customers["mobile_verified"].astype("string").isin(["True", "False"])
    known = token.isin(MOBILE_TRUE | MOBILE_FALSE).fillna(False)
    checks.add("customers", "mobile_verified.variant", "flag", (known & ~canonical).sum(),
               "yes/y/1/no/... ; mapped to True/False")
    checks.add("customers", "mobile_verified.unrecognised", "flag", (~known).sum(),
               "blank or unrecognised; set missing + flagged")
    _date_flags("customers", customers["first_order_datetime"], FIRST_ORDER_FORMATS, checks)

    orders = frames["orders"]
    raw = orders["collect_type"].astype("string")
    collect = _text(raw).str.lower()
    is_known = collect.isin(KNOWN_COLLECT).fillna(False)
    checks.add("orders", "collect_type.format", "flag", (is_known & raw.ne(collect)).sum(),
               "casing/spaces; trim + lower-case")
    checks.add("orders", "collect_type.unknown", "flag", (~is_known).sum(),
               "not delivery/pickup; set unknown + flagged")
    raw = orders["payment_method"].astype("string")
    payment = _text(raw).str.lower()
    checks.add("orders", "payment_method.format", "flag",
               (payment.notna() & raw.ne(payment)).fillna(False).sum(), "casing/spaces; trim + lower-case")
    checks.add("orders", "payment_method.missing", "flag", payment.isna().sum(),
               "blank; set to unknown")
    _date_flags("orders", orders["order_date"], ORDER_DATE_FORMATS, checks)


def _date_flags(file, values, formats, checks):
    column = values.name
    text = _text(values)
    _, invalid = parse_with_formats(values, formats)
    standard, _ = parse_with_formats(values, formats[:1])
    checks.add(file, f"{column}.missing", "flag", text.isna().sum(), "blank; kept missing")
    checks.add(file, f"{column}.other_format", "flag",
               (text.notna() & standard.isna() & ~invalid).sum(),
               f"approved alternative format; parsed (standard {formats[0]})")
    checks.add(file, f"{column}.invalid", "flag", invalid.sum(),
               "unrecognised date; set missing + flagged")


def relationship_checks(frames, checks, kept):
    """Order <-> label and label <-> customer matches on the D-01 composite keys,
    using only rows that survive the PBI-04 row rejections (as cleaning will)."""
    keys = {name: _keys(frames[name], name)[kept[name]] for name in COLUMNS}
    labels = frames["labels"][kept["labels"]]
    keys["label_customers"] = (labels[["country_code", "customer_id"]].apply(_text)
                               .assign(country_code=lambda f: f["country_code"].str.upper()))
    pairs = [
        ("orders", "orders", "labels", KEYS["orders"], "orders_without_labels"),
        ("labels", "labels", "orders", KEYS["orders"], "labels_without_orders"),
        ("labels", "label_customers", "customers", KEYS["customers"], "labels_without_customers"),
    ]
    for file, left, right, columns, check in pairs:
        found = pd.MultiIndex.from_frame(keys[left][columns]).isin(
            pd.MultiIndex.from_frame(keys[right][columns]))
        orphan = keys[left][~found]
        checks.add(file, f"join.{check}", "flag", len(orphan),
                   "no match on " + " + ".join(columns) + "; kept, left out of labelled training")
        other = orphan[columns[-1]].isin(keys[right][columns[-1]])
        checks.add(file, f"join.{check}.other_country", "flag", other.sum(),
                   f"{columns[-1]} exists only under another country; never matched by ID alone")

    for name, column in [("customers", "customer_id"), ("orders", "order_id")]:
        countries = keys[name].groupby(column)["country_code"].nunique()
        checks.add(name, f"{column}.in_several_countries", "flag", countries.gt(1).sum(),
                   "same ID used in more than one country; allowed (D-01 composite key), reported")


# --- T03: run, report, stop ---------------------------------------------------------

def validate_frames(frames, batch_id, read_problems=()):
    result = ValidationResult(batch_id)
    checks = _Checks(result)
    for file, check, detail in read_problems:
        checks.add(file, check, "fatal", 1, detail)
    if fatal_checks(frames, checks) or read_problems:
        return result
    kept = row_rejections(frames, checks)
    recoverable_flags(frames, checks)
    relationship_checks(frames, checks, kept)
    return result


def validate_batch(data_dir, suffix, batch_id=None):
    frames, problems = read_batch(data_dir, suffix)
    return validate_frames(frames, batch_id or suffix, problems)


def write_report(result, out_dir):
    """validation_report.csv (every check) + validation_summary.json (status, stop reason)."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    result.table().to_csv(out / "validation_report.csv", index=False, quoting=csv.QUOTE_MINIMAL)
    summary = {**result.summary(), "validated_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    (out / "validation_summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return out


def require_valid(result):
    """Call before cleaning, any RDS write or retraining: a fatal batch stops here."""
    if result.fatal:
        raise FatalBatchError(f"Batch {result.batch_id} rejected by validation — {result.stop_reason}")
    return result


def print_report(result, show_pass=False):
    table = result.table()
    if not show_pass:
        table = table[table["status"].ne("pass")]
    print(f"Validation {result.batch_id}: {result.status.upper()}")
    if result.stop_reason:
        print(f"Stop reason: {result.stop_reason}")
    if len(table):
        print(table.to_string(index=False))
    counts = result.summary()["checks"]
    print("Checks: " + ", ".join(f"{counts[s]} {s}" for s in STATUS_ORDER))


def main(argv=None):
    parser = argparse.ArgumentParser(description="Validate one customers/orders/labels batch.")
    parser.add_argument("--data-dir", required=True)
    parser.add_argument("--suffix", required=True, help="file suffix, e.g. practice_valid")
    parser.add_argument("--batch-id", help="defaults to the suffix")
    parser.add_argument("--out", help="folder for validation_report.csv and validation_summary.json")
    parser.add_argument("--all", action="store_true", help="also print checks that passed")
    args = parser.parse_args(argv)
    result = validate_batch(args.data_dir, args.suffix, args.batch_id)
    print_report(result, args.all)
    if args.out:
        print(f"Report written to {write_report(result, args.out)}")
    return 2 if result.fatal else 0


if __name__ == "__main__":
    raise SystemExit(main())

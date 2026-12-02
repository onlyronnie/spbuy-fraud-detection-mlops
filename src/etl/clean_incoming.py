"""PBI-29: clean one validated incoming batch with the approved PBI-04 functions.

Steps for one downloaded batch (the PBI-27 folder with <file>_<batch_id>.csv):
  1. validate it (PBI-28) and stop on a fatal batch      -> require_valid()
  2. clean it with the exact PBI-04 functions             -> clean_batch(load_batch())
  3. count, per file, input / rejected / dropped / retained and, of the retained rows,
     corrected / unchanged; check they add up            -> reconcile()
  4. log every count and reason with the batch ID, and save a batch cleaning log

No cleaning rule lives here. "Corrected" is measured by comparing each retained row with
its raw text (a value changed or was set missing), not by repeating any rule.

Usage (from the repo root):
    python -m src.etl.clean_incoming --data-dir data/incoming/<execution-id> --batch-id <batch-id>
"""
import argparse
import logging
import sys
from pathlib import Path

import pandas as pd

from src.data.clean import FatalBatchError, clean_batch, load_batch
from src.data.quality import COLUMNS
from src.data.validate import require_valid, validate_batch

log = logging.getLogger("spbuy.etl")
COUNT_COLUMNS = ["batch_id", "file", "input", "rejected", "dropped", "retained",
                 "corrected", "unchanged", "flagged"]


class ReconciliationError(FatalBatchError):
    """Cleaned counts do not add up to the input rows: stop rather than load a wrong batch."""


def _missing(values):
    """Blank text counts as missing, the same way load_batch() reads it."""
    text = values.astype("string").str.strip()
    return text.isna() | text.eq("")


def corrected_rows(raw, cleaned, columns):
    """True for each retained row where at least one value was changed or set missing.

    Text columns: compare the cleaned text with the raw text (e.g. " my" -> "MY", "Delivery"
    -> "delivery", blank payment -> "unknown"). Other columns (numbers, dates, booleans):
    a raw value that became missing counts as a correction; a plain type conversion
    ("12.50" -> 12.5) does not.
    """
    raw = raw.loc[cleaned.index]
    changed = pd.Series(False, index=cleaned.index)
    for column in columns:
        before, after = raw[column], cleaned[column]
        if pd.api.types.is_string_dtype(after) or pd.api.types.is_bool_dtype(after):
            before_text = before.astype("string").where(~_missing(before))
            after_text = after.astype("string")
            changed |= before_text.fillna("<missing>").ne(after_text.fillna("<missing>"))
        else:
            changed |= ~_missing(before) & after.isna()
    return changed


def reconcile(frames, result, batch_id):
    """Per-file counts for one batch. Raises ReconciliationError if they do not add up."""
    rows = []
    for name in COLUMNS:
        cleaned, part = getattr(result, name), result.log[result.log["file"].eq(name)]
        total = lambda action: int(part.loc[part["action"].eq(action), "rows"].sum())
        corrected = int(corrected_rows(frames[name], cleaned, COLUMNS[name]).sum())
        flags = [c for c in cleaned.columns if c.startswith("flag_")]
        flagged = int(cleaned[flags].fillna(False).any(axis=1).sum()) if flags else 0
        row = {"batch_id": batch_id, "file": name, "input": len(frames[name]),
               "rejected": total("rejected"), "dropped": total("dropped"),
               "retained": len(cleaned), "corrected": corrected,
               "unchanged": len(cleaned) - corrected, "flagged": flagged}
        if row["input"] != row["rejected"] + row["dropped"] + row["retained"]:
            raise ReconciliationError(
                f"Batch {batch_id} {name}: input {row['input']} != rejected {row['rejected']} "
                f"+ dropped {row['dropped']} + retained {row['retained']}")
        rows.append(row)
    return pd.DataFrame(rows, columns=COUNT_COLUMNS)


def reasons(result, batch_id):
    """Every rule that touched at least one row, with its reason, tagged with the batch ID."""
    used = result.log[result.log["rows"].gt(0) & ~result.log["rule"].isin(["input", "output"])]
    return used.assign(batch_id=batch_id)[["batch_id", "file", "rule", "action", "rows", "reason"]]


def clean_incoming(data_dir, batch_id, out_dir=None):
    """Validate, clean and reconcile one batch. Returns (CleanResult, counts, reasons).

    Raises FatalBatchError (from validation or cleaning) or ReconciliationError; nothing is
    returned for a batch that must not be loaded.
    """
    validation = validate_batch(data_dir, batch_id)
    require_valid(validation)                       # PBI-28: a fatal batch stops here
    log.info("Clean start | batch_id=%s | validation=%s", batch_id, validation.status)

    frames = load_batch(data_dir, batch_id)
    result = clean_batch(frames)                    # PBI-04: the only place rules are applied
    counts = reconcile(frames, result, batch_id)
    why = reasons(result, batch_id)

    for row in counts.itertuples():
        log.info("Clean counts | batch_id=%s | %s: input %d = rejected %d + dropped %d + retained %d "
                 "(corrected %d, unchanged %d, flagged %d)", batch_id, row.file, row.input,
                 row.rejected, row.dropped, row.retained, row.corrected, row.unchanged, row.flagged)
    for row in why.itertuples():
        log.info("Clean rule | batch_id=%s | %s %s %s: %d (%s)", batch_id, row.file, row.rule,
                 row.action, row.rows, row.reason)

    if out_dir is not None:
        folder = Path(out_dir) / batch_id
        folder.mkdir(parents=True, exist_ok=True)
        counts.to_csv(folder / "clean_counts.csv", index=False)
        why.to_csv(folder / "clean_reasons.csv", index=False)
        result.rejected.assign(batch_id=batch_id).to_csv(folder / "rejected.csv", index=False)
        log.info("Clean log saved | batch_id=%s | %s", batch_id, folder)
    return result, counts, why


def main(argv=None):
    parser = argparse.ArgumentParser(description="Validate and clean one incoming batch (PBI-29).")
    parser.add_argument("--data-dir", required=True, help="folder with <file>_<batch-id>.csv")
    parser.add_argument("--batch-id", required=True)
    parser.add_argument("--out-dir", default="data/processed/batches",
                        help="batch cleaning logs go to <out-dir>/<batch-id>/ (Git-ignored)")
    args = parser.parse_args(argv)

    if not log.handlers:
        handler = logging.StreamHandler(sys.stdout)
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s", "%Y-%m-%d %H:%M:%S"))
        log.addHandler(handler)
    log.setLevel(logging.INFO)
    try:
        clean_incoming(args.data_dir, args.batch_id, args.out_dir)
    except FatalBatchError as error:
        log.error("Batch stopped | batch_id=%s | %s", args.batch_id, error)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

# PBI-28 — Batch validation reports

Owner: **Elan** · Issues: #40 (PBI-28), #205, #206, #207
Status: **Ready for review — Elan, 2026-11-22.**

Code: `src/data/validate.py` · Tests: `tests/test_validate.py` (21 tests) and two end-to-end tests in `tests/test_etl_cli.py`.

## What counts as fatal (from the PBI-04 rule list)

`docs/cleaning_rules.md` decides which problems stop the batch and which only reject rows:

| Status | Meaning | Checks |
| --- | --- | --- |
| **fatal** | Whole batch stops. Nothing reaches cleaning, RDS or training. | file missing, empty or unreadable; header but no rows; required column missing (PBI-01 schema); repeated column name; no usable key (or, for labels, no usable key + `customer_id` + `is_fraud` 0/1) left in a file |
| **reject_rows** | Only those rows are rejected by PBI-04 cleaning | blank composite key; label with blank `customer_id`; `is_fraud` not 0/1; same key with different values |
| **flag** | Repairable or reportable; PBI-29 cleaning fixes or keeps it | country/ID casing and spaces; unknown country; value variants; invalid or negative numbers; blanks; other date formats; invalid dates; exact duplicates; orphans on the D-01 keys; same ID in several countries |
| **pass** | Checked, nothing found | |

A blank key or a bad label rejects the row, not the batch, because PBI-04 (approved by Veron, 2026-11-18) says so and PBI-47 expects `practice_invalid_rows` to load its valid rows. A file where *no* row is usable is unrecoverable, so it is fatal.

Batch status: `fatal` if any check is fatal, otherwise `pass_with_flags` if anything was found, otherwise `pass`.

## How it stops the pipeline (#207)

`python -m src.etl.cli ...` (PBI-27) validates right after the download and saves
`validation_report.csv` (every check) and `validation_summary.json` (status, stop reason)
in the run folder. A fatal result logs the reason and exits with **code 2** before
cleaning, RDS or retraining. Later stages (PBI-29/31/32) call `require_valid(result)`, which
raises `FatalBatchError` on a fatal batch.

Stand-alone: `python -m src.data.validate --data-dir <folder> --suffix <batch> [--out <folder>]`.

## Agreement with the cleaner

Every row-rejection, duplicate and orphan count equals what `clean_batch()` (PBI-04)
does, on all practice batches and on the base data (orphans 15 / 444 / 14, as in PBI-05).
A test keeps them in step.

**Duplicates are compared after cleaning (fixed 2026-11-25, review on #338).**
The row-rejection counts come from running the PBI-04 cleaner itself on a copy of each file,
so the report cannot disagree with what is loaded. A repeated order that differs only in
formatting (`Delivery` vs `DELIVERY`, extra spaces) is one record. It is flagged as an exact
duplicate, not rejected as a conflict. A repeat with a different value (e.g. `order_value`)
is still a conflict, and both copies are rejected. The raw files are not changed.

| Check (one order repeated in `practice_valid`) | Before the fix | After | `clean_batch()` |
| --- | --- | --- | --- |
| Only `collect_type` casing changed: conflicting duplicate | 2 rejected | 0 | 0 |
| Only `collect_type` casing changed: exact duplicate | 0 | 1 flagged | 1 dropped |
| Only `collect_type` casing changed: labels without orders | 1 | 0 | 0 |
| `order_value` changed: conflicting duplicate | 2 | 2 | 2 |

Base data (949,872 orders): every count is unchanged. Validation takes 42.5 s instead of 37.9 s
because the cleaner runs once inside it.

## Evidence: end-to-end runs (2026-11-22)

Practice files served with `python -m http.server 8000 --bind 127.0.0.1 --directory tests/fixtures/batches`
(public hosting is PBI-47-T04).

### Valid batch: `practice_valid` → PASS_WITH_FLAGS, exit 0

```text
INFO Batch start | batch_id=practice_valid | execution_id=20261122T092642Z-d61f3699
INFO Downloaded customers | 190 rows | 9 columns | 11080 bytes | sha256 936e2e40c660
INFO Downloaded orders    | 200 rows | 8 columns | 13555 bytes | sha256 577c716e38fd
INFO Downloaded labels    | 200 rows | 4 columns | 5644 bytes | sha256 ad659bc86c47
INFO Validation PASS_WITH_FLAGS | 0 fatal, 0 reject_rows, 2 flag, 75 pass | report=data\incoming\20261122T092642Z-d61f3699\validation_report.csv
OK batch_id=practice_valid execution_id=20261122T092642Z-d61f3699 validation=pass_with_flags
```

| File | Check | Status | Affected |
| --- | --- | --- | --- |
| orders | collect_type.format | flag | 197 |
| orders | payment_method.format | flag | 75 |

These are the raw spellings (e.g. `Delivery`, `Cash`) that cleaning lower-cases. Nothing fatal or rejected.

### Invalid rows: `practice_invalid_rows` → PASS_WITH_FLAGS, exit 0 (bad rows rejected)

| File | Check | Status | Affected | Manifest |
| --- | --- | --- | --- | --- |
| customers | key.blank | reject_rows | 1 | 1 ✅ |
| orders | key.blank | reject_rows | 2 | 2 ✅ |
| labels | labels.invalid_is_fraud | reject_rows | 3 | 3 ✅ |
| labels | labels.blank_customer_id | reject_rows | 1 | 1 ✅ |
| labels | key.conflicting_duplicate | reject_rows | 2 | 1 pair ✅ |
| orders | order_value.invalid_number | flag | 1 | 1 ✅ |
| orders | refund_value.negative | flag | 1 | 1 ✅ |
| orders | order_date.invalid | flag | 1 | 1 ✅ |
| orders | join.orders_without_labels | flag | 5 | — |
| labels | join.labels_without_orders | flag | 2 | — |
| labels | join.labels_without_customers | flag | 1 | — |

(The 5 orders without labels are the orders whose labels are rejected above.)

### Invalid batch: `practice_missing_column` → FATAL, exit 2

```text
INFO Batch start | batch_id=practice_missing_column | execution_id=20261122T092647Z-902aaffa
INFO Downloaded orders    | 20 rows | 7 columns | 1106 bytes | sha256 3b5b84ab2588
INFO Validation FATAL | 2 fatal, 0 reject_rows, 0 flag, 7 pass | report=data\incoming\20261122T092647Z-902aaffa\validation_report.csv
ERROR Batch rejected by validation | execution_id=20261122T092647Z-902aaffa | orders: missing required columns ['payment_method']; labels: missing required columns ['is_fraud']
ERROR Stopped before cleaning, RDS and retraining.
```

`validation_report.csv`:

```text
file,check,status,affected,detail
orders,schema.missing_columns,fatal,1,missing required columns ['payment_method']
labels,schema.missing_columns,fatal,1,missing required columns ['is_fraud']
customers,schema.missing_columns,pass,0,all required columns present
...
```

`validation_summary.json`:

```json
{
  "batch_id": "practice_missing_column",
  "status": "fatal",
  "stop_reason": "orders: missing required columns ['payment_method']; labels: missing required columns ['is_fraud']",
  "checks": {"fatal": 2, "reject_rows": 0, "flag": 0, "pass": 7}
}
```

### Other practice batches (stand-alone command)

| Batch | Status | Key results (all match `manifest.json`) |
| --- | --- | --- |
| `practice_dirty` | PASS_WITH_FLAGS | country casing 6 + 4, mobile variants 6, unrecognised 2, first-order date blank 3, collect unknown 2, payment blank 6, items blank 1, other date formats 10 |
| `practice_unmatched` | PASS_WITH_FLAGS | orphans 6 / 5 / 4, each with 1 country mismatch |
| `practice_repeat` | PASS_WITH_FLAGS | 2 exact duplicate orders |
| base data | PASS_WITH_FLAGS | orphans 15 / 444 / 14, 21,501 blank payment methods (about 75 s) |

## Fatal cases covered by tests

Missing file, empty file, unreadable (binary) file, header only, missing required
column, repeated column name, no usable composite key, no valid fraud label. Each
test checks the stop reason names the file.

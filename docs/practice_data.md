# Practice data batches (PBI-47)

Owner: Veron · Created: 2026-11-19 · Issues: #78 (PBI-47), tasks #312, #313, #314, #315

## Purpose

Shared, repeatable test inputs for the cleaner (PBI-04) and the ETL pipeline (PBIs 28–39), so the team can test without the tutor's interview URLs. Each batch uses the same three-file schema as the base data: `customers_<suffix>.csv`, `orders_<suffix>.csv`, `labels_<suffix>.csv`.

## Where they are and how to rebuild them

- Files: `tests/fixtures/batches/` (7 batches, 21 CSVs, plus `manifest.json`).
- Generator: `tests/fixtures/make_practice_batches.py`, fixed seed `1519`. Running it again produces the same rows.
- `manifest.json` is the authoritative record of each batch's row counts, planted issues and expected outcomes. The tables below copy it.
- The `.gitignore` exception `!tests/fixtures/batches/**/*.csv` commits these synthetic files only. `data/raw/` (base data) stays ignored.

```
python tests/fixtures/make_practice_batches.py                         # rebuild all batches
python tests/fixtures/make_practice_batches.py --check-base data/raw   # also confirm no ID exists in the base data
```

## Data safety

- Every value is generated. No row is copied from the base CSVs, the tutor's interview data or any real person.
- IDs are new 10-character hex strings. The base overlap check on 2026-11-19 found **0 overlapping IDs**.
- No credentials, connection strings or personal data are in any file.
- Value formats, categories and rough proportions follow the PBI-01 to PBI-03 notebook outputs (countries MY/PH/PK/TH/BD, raw payment and collect spellings, date formats). Fraud labels are synthetic and only approximate base rates. Use these batches to test the pipeline, not to judge model quality.

## Batches

| Suffix                    | Task | Rows (customers / orders / labels) | Order dates                    | What it tests                                |
| ------------------------- | ---- | ---------------------------------- | ------------------------------ | -------------------------------------------- |
| `practice_valid`          | #312 | 190 / 200 / 200                    | 2023-05-12 to 05-18            | Clean new records                            |
| `practice_dirty`          | #312 | 190 / 200 / 200                    | 2023-05-19 to 05-25            | Repairable dirty fields from PBI-02          |
| `practice_missing_column` | #313 | 19 / 20 / 20                       | 2023-07-01                     | Schema failure                               |
| `practice_invalid_rows`   | #313 | 95 / 100 / 101                     | 2023-05-26 to 05-28            | Row-level rejections and flags               |
| `practice_unmatched`      | #313 | 92 / 100 / 99                      | 2023-05-29 to 05-31            | Orphans under the PBI-01 composite keys      |
| `practice_repeat`         | #313 | 68 / 72 / 70                       | 2023-06-01 to 06-03 (new rows) | Resubmitted records and duplicate prevention |
| `practice_perf`           | #314 | 19,048 / 20,000 / 20,000           | 2023-06-04 to 06-30            | Pipeline timing (3-minute limit)             |

All dates are after the base data (2022-11-12 to 2023-05-11), so a time-based split still works.

## Planted issues and expected outcomes

### practice_valid: accept everything

- Planted: nothing.
- Cleaner: 0 rejected, 0 dropped in every file. 25 orders have `flag_refund_exceeds_order` (a normal pattern in the base data: kept and flagged).
- Pipeline: load all rows.

### practice_dirty: repair, never reject

| Planted issue                                                               | Rows | Expected cleaner action                  |
| --------------------------------------------------------------------------- | ---- | ---------------------------------------- |
| customers `country_code` lower-case or extra spaces                         | 6    | trim + upper                             |
| labels `country_code` lower-case with a space                               | 4    | trim + upper                             |
| `mobile_verified` = `yes` / `Y` / `no`                                      | 6    | mapped to True / False                   |
| `mobile_verified` = `maybe`                                                 | 2    | set missing + `flag_mobile_unrecognised` |
| `first_order_datetime` blank                                                | 3    | kept missing (no imputation)             |
| `num_orders_last_50days` written as `12.0`                                  | 4    | read as a number                         |
| `collect_type` = `delivery` / ` Pickup` / `DELIVERY `                       | 6    | trim + lower                             |
| `collect_type` = `drone`                                                    | 2    | `unknown` + `flag_collect_unknown`       |
| `payment_method` blank                                                      | 6    | `unknown`                                |
| `payment_method` = `Online Banking` / `payment on delivery` / `Credit Card` | 6    | trim + lower                             |
| `num_items_ordered` blank                                                   | 1    | kept missing (no imputation)             |
| `order_date` as `YYYY-MM-DD`                                                | 5    | parsed (approved format)                 |
| `order_date` as `YYYY/Mon/DD`                                               | 5    | parsed (approved format)                 |

- Cleaner: 0 rejected, 0 dropped, 0 invalid dates. 28 orders have `flag_refund_exceeds_order`.
- Pipeline: load all rows after repair.

### practice_missing_column: reject the whole batch

- Planted: `orders` has no `payment_method` column; `labels` has `fraud_flag` instead of `is_fraud`.
- Cleaner: `FatalBatchError` naming both problems. Nothing is cleaned.
- Pipeline: stop before any database write. RDS is unchanged.

### practice_invalid_rows: reject bad rows, keep the rest

| Planted issue                                              | Rows   | Expected cleaner action                 |
| ---------------------------------------------------------- | ------ | --------------------------------------- |
| customers blank `customer_id`                              | 1      | rejected (blank key)                    |
| orders blank `order_id`                                    | 2      | rejected (blank key)                    |
| labels `is_fraud` = blank / `unknown` / `2`                | 3      | rejected, label never invented          |
| labels blank `customer_id`                                 | 1      | rejected (cannot be linked)             |
| labels conflicting duplicate (same order, one 0 and one 1) | 1 pair | both rows rejected                      |
| orders `order_value` = `abc`                               | 1      | set missing + `flag_invalid_number`     |
| orders `refund_value` = `-3.5`                             | 1      | kept + `flag_negative_number`           |
| orders `order_date` = `2023/13/45`                         | 1      | set missing + `flag_invalid_order_date` |

- Cleaner: rejected customers 1, orders 2, labels 6. 0 dropped. 15 retained orders have `flag_refund_exceeds_order`.
- Pipeline: load valid rows, record rejected rows with their CSV row number and reason, never invent `is_fraud`.

### practice_unmatched: keep and report orphans

| Planted issue                                                   | Count |
| --------------------------------------------------------------- | ----- |
| Orders whose label was removed                                  | 5     |
| Labels for orders that are not in the file                      | 4     |
| Labels whose customer row was removed                           | 3     |
| Label with a different country from its order (same `order_id`) | 1     |

- Expected join counts with the composite keys (country normalised first): **orders without labels 6, labels without orders 5, labels without customers 4**. The country-mismatch label appears in all three, because `country_code` is part of every key.
- Cleaner: 0 rejected, 0 dropped. Orphans are valid rows.
- Pipeline: load all rows, count and report orphans, exclude unlabelled orders from labelled training (PBI-02 orphan rule).

### practice_repeat: skip what is already stored

- Contents: 50 orders with their labels and 49 customers copied exactly from `practice_valid`; 20 new orders with labels and 19 new customers; 2 of the new order rows repeated inside the file.
- Cleaner: 2 order rows dropped as exact duplicates. 0 rejected. 12 retained orders have `flag_refund_exceeds_order`.
- Pipeline: load **after** `practice_valid`. Expect the 50 orders/labels and 49 customers to be skipped, and only the 20 new orders with their labels and 19 customers inserted. Running the same batch a second time inserts nothing.

### practice_perf: timing

- About 2% of the base size, with each repairable issue at roughly its base proportion: 453 blank `payment_method`, 15 blank `first_order_datetime`, 8 customer and 6 label country variants, 3 mapped `mobile_verified`, 2 `collect_type` variants, 6 payment variants, 4 + 11 alternative date formats, 1 blank `num_items_ordered`.
- Cleaner: 0 rejected, 0 dropped. 3,417 orders have `flag_refund_exceeds_order`.
- Pipeline: accept all rows after repair and record the run time for PBI-33b, PBI-34 and PBI-39.

## Using the batches

- Cleaner: `python -m src.data.clean --data-dir tests/fixtures/batches --suffix practice_dirty`
- Repeat test order: load `practice_valid`, then `practice_repeat`, then `practice_repeat` again.
- **Load practice batches only into a test database or schema, or reset the tables afterwards.** Practice rows must not remain in the tables used for retraining or the interview demo.

## Hosting and PBI mapping (#315)

The team repo is private, so the same 21 CSVs and `manifest.json` are published in a **public, data-only repo**:
<https://github.com/onlyronnie/spbuy-practice-batches> (synthetic data only, as above).

Raw URL pattern, the same kind of public CSV URL the tutor gives at the interview:

```
https://raw.githubusercontent.com/onlyronnie/spbuy-practice-batches/main/<file>.csv
```

Example, `practice_valid` with the PBI-27 command (`src/etl/cli.py`, #337, available once merged):

```powershell
$base = "https://raw.githubusercontent.com/onlyronnie/spbuy-practice-batches/main"
python -m src.etl.cli --batch-id practice_valid `
  --customers-url "$base/customers_practice_valid.csv" `
  --orders-url "$base/orders_practice_valid.csv" `
  --labels-url "$base/labels_practice_valid.csv"
```

For a **bad-URL test** (PBI-27, PBI-38), point one argument at a file that does not exist, e.g. `$base/orders_practice_missing.csv` (HTTP 404).

### Which batch tests which PBI

| Batch                     | Use it to test                                                                             | Expected result (details above)                                                                 |
| ------------------------- | ------------------------------------------------------------------------------------------ | ----------------------------------------------------------------------------------------------- |
| Tutor `_test` URLs        | PBI-27, PBI-29–32, PBI-37 full run, PBI-39 rehearsal                                       | Dirty values repaired; new orders inserted (3 sampled order IDs not in RDS, checked 2026-11-22) |
| `practice_valid`          | PBI-27 download, PBI-29 clean, PBI-30 join, PBI-31 load, PBI-32 read-back, PBI-37 full run | Everything accepted and loaded                                                                  |
| `practice_dirty`          | PBI-29 repairs, PBI-31, PBI-37                                                             | All rows repaired, none rejected                                                                |
| `practice_missing_column` | PBI-28 schema check, PBI-38 error handling                                                 | Whole batch rejected before any database write                                                  |
| `practice_invalid_rows`   | PBI-28/29 row rejections, PBI-31 rejected-row records, PBI-38                              | Bad rows rejected with reasons; the rest loaded                                                 |
| `practice_unmatched`      | PBI-30 composite-key join, PBI-31 orphan storage, PBI-32 training excludes orphans         | Orphans stored and reported, not in `labelled_orders`                                           |
| `practice_repeat`         | PBI-31 duplicate prevention (load after `practice_valid`), PBI-38 rerun                    | Only the 20 new orders inserted; a second run inserts nothing                                   |
| `practice_perf`           | PBI-33b/34 retraining, PBI-35 MLflow logging, PBI-37 timing, PBI-39 rehearsal              | Full pipeline within 3 minutes                                                                  |

### Rules

- **Source of truth stays `tests/fixtures/batches/` in the team repo.** If the generator changes a batch, upload the new files to the public repo in the same PR and re-run the URL check below.
- Load practice batches only into a test schema, or reset afterwards (see _Using the batches_); never leave practice rows in `spbuy` before retraining or the interview.
- Never publish the base CSVs or the tutor's interview data this way.
- GitHub may cache raw files for a few minutes after an upload.

### URL check (2026-11-22)

All 21 CSV URLs returned HTTP 200, checked with:

```powershell
$base = "https://raw.githubusercontent.com/onlyronnie/spbuy-practice-batches/main"
Get-ChildItem tests\fixtures\batches\*.csv | ForEach-Object {
  $r = Invoke-WebRequest "$base/$($_.Name)" -Method Head -UseBasicParsing
  "{0}  {1}" -f $r.StatusCode, $_.Name
}
```

### Official tutor test URLs (BrightSpace announcement, 16 Nov 2026)

Use these first for a realistic end-to-end rehearsal (PBI-27, PBI-37, PBI-39). Same schema and same kinds of dirty values as the base data.

- Customers: https://liuzheng1990.github.io/teaching/data/mlops/customers_test.csv
- Orders: https://liuzheng1990.github.io/teaching/data/mlops/orders_test.csv
- Labels: https://liuzheng1990.github.io/teaching/data/mlops/labels_test.csv

The practice batches above cover what this small set does not: schema failures, invalid rows, orphans, repeated batches and pipeline timing at about 20,000 orders.

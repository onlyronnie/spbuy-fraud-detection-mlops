# PBI-38 — ETL failure test matrix

Owner: **Elan** · Issues: #51 (PBI-38), #236 (T01), #237 (T02), #238 (T03), #239 (T04)
Status: **Part 1 (#367) and part 2 ready for review (2026-11-26).** Every planned case is tested (15 tests: F01–F06 and R01–R06).
Part 2 (RDS and MLflow outages, failure after an RDS commit) is pending. It needs PBI-31 (#356) and the retraining stage.

Tests: `tests/test_etl_failures.py` (10 tests). Data: the PBI-47 practice batches in `tests/fixtures/batches`
(expected counts are read from `manifest.json`). A local HTTP server serves the files, so no internet, AWS or `.env` is needed.

```powershell
python -m unittest tests.test_etl_failures -v
```

`$env:ETL_MATRIX_OUT="data/processed/etl_test_matrix.csv"` saves the rows below from a real test run.

## Rule for every case

- **The database is guarded.** Each test replaces `get_engine()` with a guard that fails the test if any stage connects. So "database changes: none" is checked, not assumed.
- **The run says exactly where it stopped.** The exit code shows the stage, and `run_status.json` in the run folder records:
  - `stage_reached`, `status` and `exit_code`;
  - `stages_done` and `stages_not_run`;
  - `rds_changes` and `message`.

| Exit code | Meaning |
| --- | --- |
| 0 | Downloaded and validated. Later stages listed as "not run yet". |
| 1 | Download stage rejected the batch. Nothing kept. |
| 2 | Validation rejected the whole batch. Report kept, nothing cleaned or loaded. |

## Part 1: input and data failures (tested, 2026-11-25)

| # | Case | Fixture / how | Stage | Expected | Actual | Database changes | Task status | Message (from the test run) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| F01a | URL is not http(s) | `ftp://…` for orders | download | rejected, nothing kept | rejected, nothing kept | none | exit 1 | `orders: not an http(s) URL: 'ftp://example.com/orders.csv'` |
| F01b | URL returns 404 | labels URL to a missing file | download | rejected, nothing kept | rejected, nothing kept | none | exit 1 | `labels: download failed, HTTP 404 File not found` |
| F01c | Host unreachable | customers URL to a closed port | download | rejected, nothing kept | rejected, nothing kept | none | exit 1 | `customers: cannot reach URL: … actively refused it` |
| F01d | URL returns a web page | orders URL returns HTML (like a sign-in page) | download | rejected, nothing kept | rejected, nothing kept | none | exit 1 | `orders: not a readable CSV (looks like a web page)` |
| F02 | Required columns missing | `practice_missing_column` | validate | whole batch rejected before cleaning/RDS | rejected, report kept | none | exit 2 | `orders: missing required columns ['payment_method']; labels: missing required columns ['is_fraud']` |
| F03 | Conflicting IDs and other bad rows | `practice_invalid_rows` | validate | batch continues, 9 rows to reject (1 customer, 2 orders, 6 labels incl. 1 conflicting pair) | validated, `rows_to_reject=9` | none | exit 0 | `validated; 9 rows will be rejected by cleaning; not run yet: …` |
| F04a | Repeated rows inside a batch | `practice_repeat` | validate | 2 exact duplicate orders flagged, nothing rejected | validated, `rows_to_reject=0`, 2 flagged | none | exit 0 | `validated; 0 rows will be rejected by cleaning; …` |
| F04b | Same batch submitted twice | `practice_valid` run twice | download + validate | same `batch_id`, new `execution_id`, separate folders | as expected | none | exit 0 both | `validated; …; nothing written to RDS` |
| F05 | Valid batch, later stages not built yet | `practice_valid` | validate | **not** reported as OK or loaded | `VALIDATED` + "Not run yet: …" | none | exit 0 | `validated; 0 rows will be rejected by cleaning; not run yet: clean (PBI-29), RDS load (PBI-31), retrain and MLflow log (PBI-34/35); nothing written to RDS` |
| F06 | Every rejected run says why | F01b and F02 again | download / validate | an `ERROR … Batch rejected …` line with the reason, never `VALIDATED` | as expected | none | exit 1 / 2 | (as F01b, F02) |

## Misleading success fixed (T04)

| Before | After |
| --- | --- |
| A batch that was only downloaded and validated printed `OK batch_id=…` and exited 0. Nothing had been cleaned, loaded or retrained, but `OK` read like the whole ETL had worked. | It prints `VALIDATED … rows_to_reject=N`, then "Not run yet: clean (PBI-29), RDS load (PBI-31), retrain and MLflow log (PBI-34/35). Nothing was written to RDS." `run_status.json` records the same. |
| Rows that cleaning will reject were only in the report file. | `rows_to_reject=N` is on the final line, so 9 rejected rows are not hidden behind "success". |

Proof: with the old command, 5 of the 10 tests fail (F02–F05 expect `run_status.json` and `VALIDATED`). With the fix, all 10 pass.
When PBI-29/31/34 are wired in, each stage removes itself from `NOT_RUN_YET` in `src/etl/cli.py` and adds its own status.

## Part 2: outages and recovery (tested 2026-11-26, #238)

Tests: `tests/test_etl_recovery.py` (5 tests, run in order). They run the real stages the way the one-command ETL (PBI-37) chains them:
`load_new_batch()` (PBI-29/31) → retrain + `log_model()` (#363) → `record_post_load()` (PBI-31).

- Data goes into a **throwaway schema `spbuy_etl38_test`**, created from `sql/schema.sql` and dropped at the end. `spbuy` is never touched. After the run, no test schema was left, and `spbuy` still held only `base`.
- Skipped without `.env` or RDS. R04 also needs `MLFLOW_TRACKING_URI` and the shared server.
- The model in R03–R05 is a tiny stand-in in the contract shape. It only tests the stage wiring, not a real model.

| # | Case | Stage | Expected | Actual (from the test run) | Database changes | Task status | Message |
| --- | --- | --- | --- | --- | --- | --- | --- |
| R01 | RDS unreachable before the load | load | fails, nothing written, no success | `OperationalError` in 1.5 s; no `batch_runs` row; password not in the error | none | error raised | `(2003, "Can't connect to MySQL server on 'rds-unreachable.invalid'")` |
| R02 | Failure during the load (injected while inserting orders) | load | all rows rolled back, batch `failed` | `batch_runs` status `failed`; data tables unchanged | `batch_runs` row only | error raised | `RuntimeError: forced failure while inserting orders` |
| R03 / R05 | MLflow down **after** the RDS commit | retrain + log | rows kept; post-load step recorded as failed, never as success | status `loaded` + `retrain_and_log: failed` in 6.2 s (no hang) | 200 orders committed | post-load failed | `post_load retrain_and_log: failed (MODEL_LOGGING_OR_READBACK_FAILED)` |
| R04 | Rerun after R03, MLflow back | load + retrain + log | 0 new rows, then the post-load step done | inserted 0 / 0 / 0; **real** MLflow log verified (run `6b21baa8…`, experiment `spbuy-etl-integration-tests`); `retrain_and_log: done` | none (no duplicates) | success only now | `post_load retrain_and_log: done (run 6b21baa8…)` |
| R06 | Repeated batch into RDS (`practice_repeat`) | load | only the 20 new orders, once | first run 20 new orders; rerun 0 / 0 / 0 | 20 orders | success | rerun inserted nothing |

```powershell
$env:MLFLOW_TRACKING_URI = "http://spbuy-mlflow-env-1.eba-qfme5d22.us-east-1.elasticbeanstalk.com"
```
```powershell
python -m unittest tests.test_etl_recovery -v
```

## Misleading success: final check (T04, #239)

| Stage | Can it report success while something failed? | Evidence |
| --- | --- | --- |
| Download + validate (`src/etl/cli.py`) | No longer. It printed `OK` before; now `VALIDATED` + "Not run yet" (part 1) | F05 |
| Load (`load_new_batch`) | No. A failed or interrupted load is `failed`; a failed rerun of a loaded batch stays `loaded` with the error noted | R01, R02 |
| After the commit | No. The batch says `retrain_and_log: pending` until training and logging record `done` or `failed` | R03–R05 |
| Rerun | No duplicates, and it only reaches `done` after a verified MLflow log | R04, R06 |

**Remaining gap (not a PBI-38 bug):** the one-command ETL (PBI-37, Shajesh's draft #361) is not merged yet. These tests check each stage's state rules. Once PBI-37 is merged, its command must exit non-zero whenever `batch_state` ends in `failed` or `pending`.

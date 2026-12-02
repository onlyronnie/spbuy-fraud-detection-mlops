# PBI-44 (Veron): Prefect freshness, outage and timing checks

Parent: #69. Tasks: #296 (T01 freshness), #297 (T02 database unavailable), #298 (T03 timing).
Flow: `src/analytics/veron/prefect_flow.py` (PBI-43), served as the deployment
`veron-fraud-analytics/veron-analytics` on a local Prefect server. All runs were on my own laptop
on 26–27 Nov 2026. Screenshots are in `docs/evidence/veron_pbi44/`.

| Check | Result |
|---|---|
| T01: picks up new RDS data without code edits | After a permitted practice load (`practice_perf`, 20,000 orders) into the practice copy `spbuy_test`, the same served flow reported 969,872 labelled orders instead of 949,872 and rebuilt all three tables, charts and artifacts. |
| T02: database unavailable | The run failed after one retry (36 s), the error was logged without the password, and the next run after restoring the setting completed with unchanged results. |
| T03: finishes within 180 s | 94–170 s before (two runs at the same time on a new copy took 212–229 s). After reading the RDS once per run instead of six times: 36–37 s. |

## T01 (#296): freshness

**Why a separate copy.** Practice data must never be loaded into `spbuy`.
`python -m src.db.practice_db create` builds `spbuy_test` from `sql/schema.sql` and copies every
`spbuy` row into it inside the RDS. It only reads `spbuy`, and it refuses any target whose name does
not start with `spbuy_`. The flow was pointed at the copy with `$env:RDS_DB = "spbuy_test"` in the
terminal that serves it (a real environment variable wins over `.env`, see `src/config.py`), so no
code or settings file changed between the runs.

| Step | Command | Result |
|---|---|---|
| Copy | `python -m src.db.practice_db create` | batch_runs 1, customers 901,312, customer_snapshots 901,312, orders 949,889, labels 950,318 |
| Before | served flow, runs `eggplant-hawk` and `rainbow-basilisk` | 949,872 labelled orders, 104,422 fraud. All three result tables byte-identical to the `spbuy` run `bulky-hound`, so the copy is exact. |
| Download + validate | `python -m src.etl.cli --customers-url … --orders-url … --labels-url …` (`practice_perf` URLs from `docs/practice_data.md`) | `validation=pass_with_flags`: 0 fatal, 0 rejected rows, 9 flags, 68 passes |
| Load | `python -m src.db.load --incoming --data-dir data/incoming/20261126T162948Z-1dc931f4 --batch-id practice_perf` | in RDS for this batch: 19,048 customers and snapshots, 20,000 orders, 20,000 labels, 0 labels without a snapshot, 20,000 labelled orders (2,348 fraud), status `loaded`. Running the same command again inserted 0 and skipped all 20,000 rows (duplicate protection). |
| Check | `python -m src.db.practice_db status` | `spbuy` unchanged (1 batch, 949,889 orders). `spbuy_test`: 2 batches, 920,360 customers, 969,889 orders, 970,318 labels, `practice_perf: loaded, 20000 orders` |
| After | served flow, run `delightful-galago`, no code edits | 969,872 labelled orders, 106,770 fraud |

What changed in the results (before → after):

| Figure | Before | After |
|---|---|---|
| Labelled orders in the view | 949,872 | 969,872 (+20,000) |
| Fraud orders | 104,422 | 106,770 (+2,348, matches the loader's count) |
| Orders of SGD 50 and over | 947 / 2,057 = 46.0% | 954 / 2,089 = 45.7% |
| SGD 20–50 band | 5,849 / 32,025 = 18.3% | 5,927 / 32,820 = 18.1% |
| jazzcash wallet, SGD 5–10 | 271 / 438 = 61.9% | 288 / 461 = 62.5% |
| jazzcash wallet, SGD 2–5 | 606 / 1,142 = 53.1% | 622 / 1,163 = 53.5% |
| generic creditcard, SGD 50 and over | 146 / 208 = 70.2% | 146 / 211 = 69.2% |

The charts were redrawn from the new numbers and new versions of the table and report artifacts were
published (`veron-payment-collect-table`, `veron-country-collect-table`, `veron-payment-value-table`,
`veron-fraud-analytics-report`). `spbuy_test` was left on the RDS for teammates' practice loads;
`python -m src.db.practice_db create --replace` rebuilds a clean copy.

Screenshots: `06_t01_before_run_rows.png`, `07_t01_practice_load.png` (the repeat load showing the
duplicate protection), `08_t01_status_after_load.png`, `09_t01_after_run_log.png`,
`10_t01_after_run_graph.png`.

## T02 (#297): database unavailable

**How.** In the terminal that serves the flow: `$env:RDS_PORT = "3307"`, then restart the served flow.
The RDS only listens on 3306, so every connection attempt times out. `.env` was not edited, and no
other terminal or teammate was affected.

| Time (26 Nov) | Run `beige-wyvern` |
|---|---|
| 23:43:26 | `Create run folder` Completed |
| 23:43:41 | `query-rds-payment-collect` failed: `OperationalError (2003, "Can't connect to MySQL server … (timed out)")` after the 15 s connect timeout in `get_engine()`, then `Retry 1/1 will start 5 second(s) from now` |
| 23:44:01 | second attempt timed out: `Retries are exhausted`. Flow run `Failed` after 36 s; the later tasks never started. |

The error, with its full traceback, is in the flow run's logs in the Prefect UI. It names the RDS host,
never the password.

**Recovery.** `Remove-Item Env:RDS_PORT`, restart the served flow, trigger again: run
`attentive-capuchin` (23:54) Completed in 1 min 36 s, and its three result tables are byte-identical
to those of `bulky-hound`, the normal run before the test.

These runs used the flow before the T03 change, so its task is named `query-rds-payment-collect`.
Screenshots: `02_t02_failed_run_graph.png`, `03_t02_failed_run_error_log.png`,
`04_t02_retry_terminal.png`, `05_t02_recovery_run.png`.

## T03 (#298): timing

Every measured run. Durations are Prefect's flow-run durations (start to finish). The served
process picked each run up 7–14 s after it was triggered (e.g. `bulky-hound` triggered 23:37:46,
started 23:37:58), so trigger to final chart is the duration plus at most about 14 s.

| Run | Purpose | Database | Duration | Within 180 s |
|---|---|---|---|---|
| bulky-hound | timing | spbuy | 1 min 34 s | yes |
| beige-wyvern | T02 failure (on purpose) | none | 36 s | n/a |
| attentive-capuchin | T02 recovery, timing | spbuy | 1 min 36 s | yes |
| eggplant-hawk | T01 before | spbuy_test | 3 min 49 s | **no**: ran at the same time as rainbow-basilisk on the just-created copy |
| rainbow-basilisk | T01 before | spbuy_test | 3 min 32 s | **no**: same |
| delightful-galago | T01 after | spbuy_test | 2 min 19 s | yes |
| fearless-ferret | timing, after a busy hour on the RDS | spbuy | 2 min 50 s | yes, 10 s to spare |
| t03-after-1 | timing after the change | spbuy | 37 s | yes |
| t03-after-2 | timing after the change | spbuy | 37 s | yes |
| t03-after-3 | timing after the change | spbuy | 36 s | yes |

**Why it was slow.** Each analysis's `load_summary()` sends two queries (its table and its excluded-row
count), and each query reads the whole `labelled_orders` view, a join of orders, labels and customer
snapshots of about 950,000 rows. One refresh therefore read the view six times, one after another,
and became much slower whenever the RDS was busy. At the interview the team ETL (load and retraining)
runs on the same RDS just before the Prefect demos.

**The change (optimise and remeasure, as #298 requires).** `src/analytics/veron/combined_read.py`
reads the view once, grouped by every column the three analyses use (a few hundred rows come back).
Each query module's new `summary_from_groups()` applies that analysis's own filter and grouping in
pandas. `load_summary()` is unchanged, so each query module still runs on its own.
The flow is now: `Create run folder` → `Query RDS` (once) → for each analysis `Summarise` →
`Analyse` → `Save chart and table` → `Publish report`.

**Same results.** `tests/test_veron_combined_read.py` runs the original two queries and the new
single query on the same test table, including rows each analysis must exclude, and checks the
summaries, totals, excluded counts and headlines are equal. A deliberately wrong filter makes it fail.
On the real `spbuy` data, the three `t03-after` runs produced tables identical to `fearless-ferret`
(the last run before the change). The only difference is the order of three groups that all have a
0% fraud rate. The headline and decision text files are byte-identical.

Note: the runs on 26 Nov (23:37–23:54) were served from a terminal that used the global Python 3.13
instead of the project `.venv`; all runs from 27 Nov 00:29 used the `.venv`. Their result tables
are identical. A Windows-only `asyncio … ConnectionResetError: [WinError 10054]` message sometimes
appears in the serving terminal as a run finishes; the run still ends `Completed`. It is Python's
Windows clean-up noise and does not affect the results.

Screenshots: `01_runs_before_optimisation.png`, `11_t03_runs_after_optimisation.png`.

## Reproduce

From the repo root, with the `.venv` active and `.env` filled in:

```
prefect server start                                   # terminal A
python -m src.analytics.veron.prefect_flow             # terminal B: serve the flow
prefect deployment run "veron-fraud-analytics/veron-analytics" --flow-run-name t03-after-4 --watch   # terminal C

python -m src.db.practice_db create        # practice copy of spbuy (spbuy is only read)
python -m src.db.practice_db status
python -m src.db.practice_db drop --confirm spbuy_test
python -m unittest tests.test_veron_combined_read tests.test_practice_db -v
```

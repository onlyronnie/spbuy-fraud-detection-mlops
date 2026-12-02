# PBI-44 (Titus): Prefect freshness, outage and timing checks

Parent: #71. Tasks: #302 (T01 freshness), #303 (T02 database unavailable), #304 (T03 timing).
Flow: `src/analytics/titus/prefect_flow.py` (PBI-43), served as the deployment
`titus-fraud-analytics/titus-analytics` on a local Prefect server (`prefect server start`).
All runs were on my own laptop on 28 Nov 2026. Screenshots are in `docs/evidence/titus_pbi44/`.

| Check | Result |
|---|---|
| T01: picks up new RDS data without code edits | After a permitted practice load (`practice_valid`, 200 orders) into the practice copy `spbuy_test`, the same served flow reported 950,072 labelled orders instead of 949,872 and rebuilt all three tables, charts and artifacts. |
| T02: database unavailable | The run failed after one retry (35 s), the error was logged without the password, and the next run after restoring the setting completed with unchanged results. |
| T03: finishes within 180 s | 115 s and 124 s before, 24-29 s after reading the RDS once per run instead of six times. |

## T01 (#302): freshness

**Why a separate copy.** Practice data is never loaded into `spbuy`. The practice copy `spbuy_test` already
existed (built by `python -m src.db.practice_db create`, which only reads `spbuy` and refuses any target not
named `spbuy_*`) and held no extra batches. The served flow was pointed at it with
`RDS_DB=spbuy_test` set only in the terminal that serves it, so no code or settings file changed between runs.

| Step | Command | Result |
|---|---|---|
| Before | served flow, run `omniscient-jaguarundi` | 949,872 labelled orders, 104,422 fraud |
| Download + validate | `python -m src.etl.cli --customers-url ... --orders-url ... --labels-url ...` (public practice URLs for `practice_valid`, see `docs/practice_data.md`) | `validation=pass_with_flags`: 0 fatal, 0 rejected rows, 2 flags, 75 passes |
| Load | `python -m src.db.load --incoming --data-dir data/incoming/20261128T095808Z-d69c9490 --batch-id practice_valid` | inserted 190 customer snapshots, 200 orders, 200 labels; 200 labelled orders (20 fraud); status `loaded`. Running it again inserted 0 and skipped everything (duplicate protection). |
| Check | `python -m src.db.practice_db status` | `spbuy` unchanged (1 batch, 949,889 orders). `spbuy_test`: 2 batches, 950,089 orders, `practice_valid: loaded, 200 orders`. |
| After | served flow, run `banana-tench`, no code edits | 950,072 labelled orders, 104,442 fraud |

What changed in the results (before to after):

| Figure | Before | After |
|---|---|---|
| Labelled orders in the view | 949,872 | 950,072 (+200) |
| Fraud orders | 104,422 | 104,442 (+20, matches the loader's count) |
| Verified customers (query 1) | 104,348 / 949,233 | 104,368 / 949,433 |
| Groups in the query 1 table | 44 | 52 |
| Orders with a cancellation rate (query 2) | 905,928 (43,944 left out) | 906,116 (43,956 left out) |
| Refund requests 4+ (query 3) | 9,495 / 60,770 = 15.6% | 9,497 / 60,791 = 15.6% |

The charts were redrawn and new versions of the table and report artifacts were published.
`spbuy_test` was left with `practice_valid` loaded; `python -m src.db.practice_db create --replace`
rebuilds a clean copy.

Screenshots: `03_after_load_run_950072_rows.jpg` (the after run reading 950,072 rows).

## T02 (#303): database unavailable

**How.** In the terminal that serves the flow: `RDS_PORT=3307`, then restart the served flow. The RDS only
listens on 3306, so every connection attempt times out. `.env` was not edited.

| Time (28 Nov) | Run `chocolate-loris` |
|---|---|
| 18:02:06 | `Create run folder` Completed |
| 18:02:21 | `query-rds-verified-gap` failed: `OperationalError (2003, "Can't connect to MySQL server ... (timed out)")` after the 15 s connect timeout, then `Retry 1/1 will start 5 second(s) from now` |
| 18:02:41 | second attempt timed out: `Retries are exhausted`. Flow run `Failed` after 35 s; the later tasks never started. |

The error is in the flow run's logs in the Prefect UI. The run on 28 Nov (screenshot below) was recorded before the review fix and showed the raw driver message, which names the RDS host (never the password). **Since the review of #385/#386 every Titus database read goes through the shared `explained_errors()` helper (`src/db/connection.py`)**, so the log now shows only `RDS problem [MySQL 2003]: cannot reach the RDS; check RDS_HOST and RDS_PORT, ...`, with no host name and no password. `tests/test_titus_db_errors.py` injects a driver error that contains a fake host and password and checks that neither survives, for the three analyses, the combined read and the Prefect task (and that the engine is disposed).

**Recovery.** Restart the served flow without `RDS_PORT` and trigger again: run `impetuous-mackerel`
Completed in 28.5 s, and its three result tables are identical to those of `omniscient-jaguarundi`, the
normal run before the test.

Screenshot: `02_database_down_failed_run.jpg`.

## T03 (#304): timing

Durations are Prefect's flow-run durations. The served process picks a run up 7-14 s after it is
triggered, so trigger to final chart is the duration plus at most about 14 s.

| Run | Purpose | Database | Reads of the view | Duration | Within 180 s |
|---|---|---|---|---|---|
| ultra-stork | PBI-43 evidence | spbuy | 6 | 1 min 49 s | yes |
| omniscient-jaguarundi | T01 before | spbuy_test | 6 | 1 min 55 s | yes |
| banana-tench | T01 after | spbuy_test | 6 | 2 min 4 s | yes, 56 s to spare |
| chocolate-loris | T02 failure (on purpose) | none | 0 | 35 s | n/a |
| impetuous-mackerel | T02 recovery, timing | spbuy | 1 | 28.5 s | yes |
| gentle-kittiwake | timing | spbuy | 1 | 25.4 s | yes |
| purring-armadillo | timing | spbuy | 1 | 24.0 s | yes |

**Why it needed optimising.** Each analysis's `load_summary()` sends two queries (its table and its
excluded-row count), and each reads the whole `labelled_orders` view, a join of about 950,000 rows. One
refresh therefore scanned the view six times. It passed, but the time grew from 109 s to 124 s within an
hour, and the team's ETL runs on the same RDS before the demos, so a busy RDS could push it over 180 s.

**The change.** `src/analytics/titus/combined_read.py` scans the view once, grouped by every column the three
analyses use (about 2,850 rows come back, 31 s). Each query module's new `summary_from_groups()` applies that
analysis's own filter and grouping in pandas. `load_summary()` is unchanged, so each module still runs on its
own. The flow is now: `Create run folder`, `Query RDS` (once), then for each analysis `Summarise`, `Analyse and
chart`, `Save table`, then `Publish report`.

**Same results.** On the real `spbuy` data, each module's `summary_from_groups()` returned exactly the same
summary table, total rows and excluded rows as its `load_summary()` (checked for all three). The three
timing runs above produced summary text files and tables identical to the pre-change run `omniscient-jaguarundi`.

**Tests (review of #386).** `tests/test_titus_combined_read.py` builds a `labelled_orders` table in in-memory SQLite (no RDS), including rows each analysis excludes, values on the cancellation and value band edges and case variants (`card`/`CARD`, `PK`/`pk`), and checks that each `summary_from_groups()` equals its `load_summary()` (summary, total and excluded rows) and that sparse-group decisions match. A review found that regrouping text keys in pandas could split `card` and `CARD` that the database's case-insensitive GROUP BY keeps together; `regroup()` now merges text keys case-insensitively. The case-variant test fails on the old code and passes now, and the three analyses still match their original queries on the live data.

Screenshot: `01_runs_overview_timings.jpg` (run durations; the red dot is the deliberate failure).

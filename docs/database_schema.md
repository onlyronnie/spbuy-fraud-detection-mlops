# PBI-09 — RDS database schema

Owner: **Elan** · Issues: #9 (PBI-09), #136, #137, #138
Status: **Ready for review — Elan, 2026-11-22.**

Database: `spbuy` on the PBI-08 RDS (MySQL 8.4.11). Keys follow D-01.

## Tables

| Table | Key | Holds |
| --- | --- | --- |
| `batch_runs` | `batch_id` | One row per load: source, status, start/finish time, row counts, message |
| `customers` | `country_code + customer_id` | Customer identity and the batch it first appeared in |
| `customer_snapshots` | `country_code + customer_id + batch_id` | Customer values (mobile_verified, 50-day counts, first order date, flags) as they were in that batch |
| `orders` | `country_code + order_id` | Cleaned order values, `flag_*` columns, batch |
| `labels` | `country_code + order_id` | `customer_id`, `is_fraud` (0/1), batch, `snapshot_batch_id` |
| `labelled_orders` (view) | — | orders + labels + the linked customer snapshot. Only fully matched rows. Use this for training and analysis. **Training:** pick inputs with `build_features()` (PBI-06) only; `refund_value`, the 50-day counters and `mobile_verified` are for analysis only (possible leakage). |

Clean business values are stored (payment_method, collect_type, country_code, counters). No scaling or encoding is stored; that happens inside model training (PBI-06, PBI-18).

## Foreign keys

| From | To |
| --- | --- |
| every table's `batch_id` | `batch_runs` |
| `customer_snapshots` | `customers` |
| `labels (country_code, customer_id, snapshot_batch_id)` | `customer_snapshots` |

**No foreign key from labels to orders, on purpose.** Orphan labels (444 in the base data) are kept for audit, so RDS counts match the source files. The `labelled_orders` view drops them.

## How an order gets its customer snapshot

1. Each batch adds a `customer_snapshots` row for every customer in that batch.
2. When a label is loaded, the loader sets `snapshot_batch_id` to the latest snapshot of that customer **at load time**.
3. Later batches add new snapshots but never change `snapshot_batch_id` on older labels. Old orders keep the customer values they were loaded with.
4. If the customer does not exist (14 base labels), `snapshot_batch_id` stays empty and the label is not in the view.

A snapshot records what the file contained, not proof of what was known when the order was placed (see PBI-06).

## Duplicates and reruns (upsert policy)

| Situation | Action |
| --- | --- |
| New key | Insert |
| Same key, same values | Skip (counted as skipped) |
| Same key, different values (orders, labels) | Do not overwrite. Reject the row and record the count per table in `batch_runs.message` (counts only, so the `TEXT` column cannot overflow) |
| Customer already exists | Keep the `customers` row; add a new snapshot for this batch |
| Same batch loaded again | Every row already exists, so nothing changes |

## Batch states and failure recovery

| Status | Meaning |
| --- | --- |
| `started` | Load began |
| `loaded` | All rows committed |
| `failed` | Load stopped; reason in `message` |

- Each batch loads in **one transaction**. If anything fails, the whole batch is rolled back, so there are no half-loaded batches.
- The `batch_runs` row is written and updated outside that transaction, so a failure is still recorded.
- To retry, rerun the same batch. The upsert rules make a rerun safe.

### Load times (`started_at`, `finished_at`)

- Both come from the MySQL clock (`CURRENT_TIMESTAMP`, UTC), never the laptop clock, so `finished_at - started_at` is the real load time.
- They describe the load that **committed** the batch's rows. A rerun of an already `loaded` batch adds nothing, so it keeps both times.
- This matters for labels whose customer is not in their own batch: they link to the snapshot of the batch with the latest `started_at`. If a rerun reset `started_at`, an old batch would look like the newest one.
- A new or previously `failed` batch gets a fresh `started_at` when it is (re)loaded.

## Run and test

In MySQL Workbench, connected to the RDS:

1. Open and run `sql/schema.sql` (safe to rerun).
2. Open and run `tests/test_schema.sql`. Every result row should say **PASS**. All test rows are rolled back.

| Test | Checks |
| --- | --- |
| T1–T3 | Duplicate order, label and customer keys are rejected |
| T4 | `is_fraud` must be 0 or 1 |
| T5–T6 | Missing snapshot or batch references are rejected |
| T7 | Same `order_id` in two countries stays two orders |
| T8 | View has one row per labelled order |
| T9 | A later customer update leaves older orders unchanged |
| T10 | Orphan label is stored but not in the view |

## Results (2026-11-22, RDS `almlopca1`, MySQL Workbench)

- `sql/schema.sql`: all statements succeeded. Only warning: `spbuy` already existed (created in PBI-08).
- `tests/test_schema.sql`: **T1–T10 and Cleanup all PASS**. No test rows left behind.

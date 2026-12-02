# PBI-11 — Historical baseline load into RDS

Owner: **Elan** · Issues: #11 (PBI-11), #140, #141, #142
Status: **Ready for review — Elan, 2026-11-22.**

## How to run

```powershell
python -m src.db.load --data-dir data/raw --suffix base --batch-id base
```

Needs `.env` (PBI-36) and the tables from `sql/schema.sql` (PBI-09). The same
command loads any new batch by changing `--suffix` and `--batch-id` (PBI-31).

## What the loader does (`src/db/load.py`)

1. Cleans the batch with `clean_batch()` (PBI-04).
2. Records the batch in `batch_runs` as `started`.
3. In **one transaction**: copies rows to temporary staging tables, counts
   new / same / conflicting rows, then inserts only new rows.
4. Customers: one identity row each; every batch adds its own snapshot.
5. Labels point to this batch's customer snapshot, or the latest earlier one.
6. Marks the batch `loaded` with row counts, or `failed` with the reason.

Same key + same values → skipped. Same key + different values → rejected,
never overwritten, and listed in `batch_runs.message`.

## Base load result (#141)

| Check | Source (cleaned CSV) | RDS | Match |
| --- | --- | --- | --- |
| Customers | 901,312 | 901,312 | ✅ |
| Customer snapshots | 901,312 | 901,312 | ✅ |
| Orders | 949,889 | 949,889 | ✅ |
| Labels | 950,318 | 950,318 | ✅ |
| Labels without a customer (no snapshot) | 14 | 14 | ✅ PBI-02 |
| `labelled_orders` view | 949,872 | 949,872 | ✅ PBI-05 join |
| Fraud orders in view | 104,422 | 104,422 | ✅ PBI-05 join |
| Rejected rows | — | 0 | ✅ |
| `batch_runs.status` | — | `loaded` | ✅ |

Load time: **about 7 minutes** for the first load (2.8M rows from a laptop to a db.t3.small in us-east-1), measured by the loader's own timer.

**Times in `batch_runs` (review fix, 2026-11-23).** The `base` row showed started_at 06:36:34 and finished_at 14:47:03. Two bugs caused this:

- **The rerun reset `started_at`.** So the row described the rerun (#142), not the first load. The rerun took about 10.5 minutes because it stages and compares every row again.
- **`finished_at` used the laptop clock (SGT, UTC+8)** while `started_at` used MySQL (UTC).

Both are fixed in `src/db/load.py`, with tests 7 and 8. The stored `finished_at` was moved back 8 hours to UTC (06:47:03), so the row now shows the rerun correctly as about 10.5 minutes. The exact first-load times were overwritten by the rerun and cannot be recovered; the 7 minutes above comes from the loader's timer.

## Rerun of the same batch (#142)

Same command run again on the same files:

| Table | Staged | New | Skipped (same values) | Rejected |
| --- | --- | --- | --- | --- |
| Customer snapshots | 901,312 | 0 | 901,312 | 0 |
| Orders | 949,889 | 0 | 949,889 | 0 |
| Labels | 950,318 | 0 | 950,318 | 0 |
| Customers | — | 0 | — | — |

All RDS counts after the rerun were **identical** to the first load (same
table above), the 14 labels without a snapshot were unchanged, and
`batch_runs.status` was `loaded`. No duplicates; snapshot links unchanged.

## Failure recovery (observed)

The first base-load attempt hung on a slow join between two temporary tables.
It was stopped manually. The database rolled back every change, all four
tables stayed at 0 rows, and `batch_runs` recorded
`failed: Query execution was interrupted`. The step was moved into pandas and
the load was rerun successfully.

## Tests (`tests/test_load.py`)

Run against a throwaway schema `spbuy_loader_test` on the RDS (created and
dropped by the tests; `spbuy` is never touched). Skipped without `.env`.

| Test | Checks |
| --- | --- |
| 1 | First load stores every practice row |
| 2 | Rerunning the same batch inserts nothing |
| 3 | Repeat batch adds only the 20 new orders; old orders keep their snapshot |
| 4 | A changed value for an existing key is rejected, not overwritten |
| 5 | A failing batch is rolled back and marked `failed` |
| 6 | Orphan rows are stored but not in `labelled_orders` |
| 7 | Load A → B → rerun A: A keeps its time, and a later label links to B's snapshot |
| 8 | `started_at` and `finished_at` use the same (MySQL) clock |

All 8 pass. Tests 7 and 8 fail on the old loader, which shows they catch both bugs.

## Notes

- PBI-10 (Veron) is not merged yet; `engine_from_settings()` uses
  `src/config.py` directly and can be swapped for the shared helper later.
- Shajesh's `reconcile_readback()` (draft PR #333) can be run against the
  `labelled_orders` view for a column-by-column comparison once merged.

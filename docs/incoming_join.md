# PBI-30 — Join incoming batches without fitting learned transforms

Owner: **Veron** · Issue: [#42](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/42) ·
Tasks: #211, #212, #213 · Builds on PBI-05 (join), PBI-06 (features), PBI-29 (clean)

## Where it sits

download (PBI-27) → validate (PBI-28) → clean (PBI-29) → **join + model inputs (PBI-30)** →
load (PBI-31) → training data from RDS (PBI-32)

`src/etl/join_incoming.py` → `join_incoming(cleaned, batch_id, out_dir)`. It writes no new
join or feature rule. It calls the shared functions:

| Step | Function | Reuses |
| --- | --- | --- |
| Join through labels on the D-01 keys | `join_labelled_orders()` | PBI-05 `src/data/join.py` |
| List orphan and conflicting references with keys | `references()` | PBI-05 unmatched list + PBI-04 rejected rows |
| Cleaned business columns RDS stores | `business_tables()` | PBI-11 loader column list |
| Model inputs for the labelled orders | `model_inputs()` | PBI-06 `build_features()` |
| Check every step's counts | `reconcile_join()` | stops the batch with `ReconciliationError` |

## Orphan vs conflict

- **Orphan:** no match on the composite key, e.g. an order with no label. RDS still stores it
  (PBI-02 orphan rule), but it is not a labelled order and gets no model inputs.
- **Conflict:** the ID exists in the other file **under another country**, so it is never
  matched by ID alone (D-01). Or the cleaner rejected a key that appeared twice with
  different values (PBI-04 `key.conflicting_duplicate`).

A label whose customer is not in this batch's customers file is reported as an orphan here.
When RDS loads it, PBI-11 links it to that customer's latest earlier snapshot if one exists.
That makes the `labelled_orders` view the final word on training rows (PBI-32).

## Nothing is fitted

`build_features()` computes each row's five inputs (`log_order_value`, `order_value_per_item`,
`payment_method`, `collect_type`, `country_code`) from that row alone. Imputation, scaling and
encoding stay inside model training after the split (PBI-06, PBI-18). The tests prove it:

- A practice_valid row gets **identical inputs** alone, inside its batch, and next to 20,000
  practice_perf rows. Any fitted scaler, encoder, imputer or learned threshold would change them.
- Missing values stay missing (no imputation), and an unseen payment method passes through
  unchanged (no learned category list).
- The inputs contain only the order key and the five PBI-06 fields: no `is_fraud`, refund,
  customer snapshot or date column.

## Practice batch results (PBI-47 fixtures, 25 Nov 2026)

| Batch | Orders | Labels | Customers | Orders without label | Labels without order | Labels without customer | Conflicts | Labelled orders | Input rows | Checks |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| practice_valid | 200 | 200 | 190 | 0 | 0 | 0 | 0 | 200 | 200 | 7/7 |
| practice_dirty | 200 | 200 | 190 | 0 | 0 | 0 | 0 | 200 | 200 | 7/7 |
| practice_invalid_rows | 98 | 95 | 94 | 5 | 2 | 1 | 2 | 92 | 92 | 7/7 |
| practice_unmatched | 100 | 99 | 92 | 6 | 5 | 4 | 3 | 91 | 91 | 7/7 |
| practice_repeat | 70 | 70 | 68 | 0 | 0 | 0 | 0 | 70 | 70 | 7/7 |
| practice_perf | 20,000 | 20,000 | 19,048 | 0 | 0 | 0 | 0 | 20,000 | 20,000 | 7/7 |

Counts are after cleaning (PBI-29). practice_unmatched matches the manifest (6 / 5 / 4). Its 3
conflicts are the planted order/label pair under different countries, and that label's customer.
practice_invalid_rows' 2 conflicts are the rejected conflicting duplicate label pair, which is why
its order appears under "orders without label".

**practice_unmatched reconciliation** (`join_reconciliation.csv`):

| Check | Expected | Actual | What explains the difference |
| --- | --- | --- | --- |
| orders joined to labels | 100 | 100 | cleaned orders = orders with a label + orders without a label |
| labels joined to orders | 99 | 99 | cleaned labels = labels with an order + labels without an order |
| labelled orders joined to customers | 94 | 94 | order-label matches = labelled orders + matches whose customer is not in this batch |
| model input rows | 91 | 91 | one input row per labelled order, same keys in the same order |
| RDS orders rows | 100 | 100 | every cleaned order is stored, orphans included |
| RDS labels rows | 99 | 99 | every cleaned label is stored, orphans included |
| RDS customer_snapshots rows | 92 | 92 | every cleaned customer is stored, orphans included |

**Repeat runs:** running a batch twice gives identical frames and the same fingerprint. The same
records with the rows in reverse order also give the same fingerprint. The 50 orders re-sent in
practice_repeat get exactly the inputs they got in practice_valid.

Validate + clean + join of practice_perf (20,000 orders) took about 2 seconds.

## Run it

```powershell
python -m src.etl.join_incoming --data-dir tests/fixtures/batches --batch-id practice_unmatched
python -m src.etl.join_incoming --data-dir data/incoming/<execution-id> --batch-id <batch-id>
```

Saved to `data/processed/batches/<batch-id>/` (Git-ignored), every row tagged with the batch ID:
`join_report.csv`, `join_references.csv`, `join_reconciliation.csv`, `model_inputs.csv`, plus
the PBI-29 cleaning files.

## Tests

`python -m unittest tests.test_join_incoming -v` → 15 tests, no RDS or network needed.

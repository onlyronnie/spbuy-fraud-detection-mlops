# PBI-05 — Labelled-order join report

Owner: **Elan** · Issues: #5 (PBI-05), #125, #126, #127
Status: **Ready for review — Elan, 2026-11-22.**

## What the join does

`src/data/join.py` → `join_labelled_orders(customers, orders, labels)`

1. Takes the cleaned output of `clean_batch()` (PBI-04).
2. Stops with `JoinError` if any key is duplicated, a label has no `customer_id`, or `is_fraud` is not 0/1.
3. Joins using decision D-01 (no new keys):
   - orders ↔ labels on `country_code + order_id` (one-to-one)
   - labels ↔ customers on `country_code + customer_id` (many-to-one)
4. Keeps only fully matched rows. Unmatched rows are listed with a reason, never guessed.
5. Checks one row per order in the output.
6. Customer flag columns that share a name with order flags get a `customer_` prefix.

Run it:

```powershell
python -m src.data.join --data-dir data/raw --suffix base
python -m src.data.join --data-dir data/raw --suffix base --out data/processed/pbi05
```

`--out` saves `labelled_orders.csv`, `unmatched.csv` and `join_report.csv`.

## Base data result (2026-11-22)

| Check | Rows | Matches |
| --- | --- | --- |
| Orders in | 949,889 | D-01 |
| Labels in | 950,318 | D-01 |
| Customers in | 901,312 | D-01 |
| Orders without a label | 15 | D-01 / PBI-02 |
| Labels without an order | 444 | D-01 / PBI-02 |
| Labels without a customer | 14 | D-01 / PBI-02 |
| Order–label matches | 949,874 | D-01 |
| Labelled orders without a customer | 2 | PBI-03 EDA |
| **Labelled orders out** | **949,872** | D-01 full path |
| Fraud orders out | 104,422 (10.99%) | PBI-03 EDA |

- One row per `(country_code, order_id)`: confirmed.
- `is_fraud` only 0 or 1: confirmed.
- No row multiplication: 949,872 ≤ 949,874 order–label matches.
- Runtime: about 1 minute including cleaning.

## Tests

`tests/test_join.py` — 11 tests:

- Composite keys, including the same `order_id` in two countries
- A customer with many orders is not duplicated
- Orphans in every direction are excluded and counted
- Country mismatch is not matched by ID alone
- Duplicate keys and invalid labels stop the join
- Inputs are not changed
- Practice batches: `practice_unmatched` matches the manifest (6 / 5 / 4); every batch has one row per order

Full suite: `python -m unittest discover -s tests` → **56 tests OK**.

## Hand-offs

- **PBI-06 (Shajesh):** use `result.data` as the input to `build_features()`.
- **PBI-30 (Veron):** reuse `join_labelled_orders()` for every new batch.
- **PBI-11:** the unmatched rows are still loaded to RDS; only the labelled training set excludes them.

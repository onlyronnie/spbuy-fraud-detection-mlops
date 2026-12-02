# Design decisions — SP-buy Fraud Detection (ST1519 CA1)

This file records team decisions and the evidence behind them. Each entry lists the owner, date, status and where the evidence can be reproduced.

---

## D-01 · Join keys and join path for customers, orders and labels

|             |                                                                              |
| ----------- | ---------------------------------------------------------------------------- |
| PBI / tasks | PBI-01 (#1) — T01 #112, T02 #114, T03 #115, T04 #116                         |
| Owner       | Veron                                                                        |
| Date        | 2026-11-17                                                                   |
| Status      | Proposed — awaiting independent teammate rerun and review (PBI-01-T05, #117) |
| Evidence    | [`notebooks/01_profile.ipynb`](../notebooks/01_profile.ipynb), sections 1–5  |

### Data version profiled

| File               | Rows    | Columns | SHA-256                                                          |
| ------------------ | ------- | ------- | ---------------------------------------------------------------- |
| customers_base.csv | 901,312 | 9       | 501c06997d496e127d3e1b2c28d34b47dfe0dcf124f90abf83de60867f557c7e |
| orders_base.csv    | 949,889 | 8       | 934d9143861feac2c00aaa9bf782418e52959d13cfa7fd47b67ebf79f10e67f8 |
| labels_base.csv    | 950,318 | 4       | cde4cc62977ba48f4402a8bac756518fceb5e899cdbeb420a773936d376d5ce4 |

All three files match the columns listed in spec Appendix A1 exactly (notebook §1.1).

### Decision

1. **Keys**
   - customers: `country_code + customer_id`
   - orders: `country_code + order_id`
   - labels: `country_code + order_id` (one row per order; also carries `customer_id`)
2. **Normalise `country_code` before any key check, join or load:** trim spaces and convert to upper case.
3. **Join path:** orders ↔ labels on `country_code + order_id` (one-to-one), then labels ↔ customers on `country_code + customer_id` (many-to-one — a customer can have many orders). `labels` is the only bridge between orders and customers.

### Evidence (normalised country_code unless stated)

| Check                                 | Result                                                                                                                            | Notebook   |
| ------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------- | ---------- |
| Exact duplicate rows                  | 0 in all three files                                                                                                              | §3         |
| Null or blank key values              | 0 in all key columns                                                                                                              | §4.1       |
| Composite keys unique                 | Yes in all three files, on raw and normalised values                                                                              | §4.1, §4.4 |
| country_code variants                 | Lowercase `pk` 225, `my` 165 (customers); `my` 121, `ph` 180 (labels); none in orders. After normalising: MY, PH, PK, TH, BD only | §4.2, §4.4 |
| order_id reused across countries      | 3 IDs (e.g. `431b5e1fcd` in MY and PK) with different order details                                                               | §4.3       |
| customer_id reused across countries   | 0 — the 146 apparent cases in labels were all caused by lowercase codes                                                           | §4.3, §4.4 |
| orders ↔ labels                       | 949,874 matched; 15 orders without a label; 444 labels without an order; one_to_one OK; no row multiplication                     | §5.1       |
| labels ↔ customers                    | 950,304 matched; 14 labels without a customer; 279,054 customers without a labelled order; many_to_one OK; no row multiplication  | §5.1       |
| Full path orders → labels → customers | 949,872 of 949,889 orders                                                                                                         | §5.2       |

### Rejected alternatives

| Alternative                                                               | Joined rows     | vs accepted | Why rejected                                                                                                                           | Notebook |
| ------------------------------------------------------------------------- | --------------- | ----------- | -------------------------------------------------------------------------------------------------------------------------------------- | -------- |
| orders ↔ labels on `order_id` only                                        | 949,880         | +6          | The 3 cross-country order_ids pair with the wrong order                                                                                | §5.4     |
| orders ↔ labels on the composite key **without** normalising country_code | 949,573         | −301        | Lowercase codes fail to match (121 `my` + 180 `ph` labels)                                                                             | §5.4     |
| labels ↔ customers on `customer_id` only                                  | 950,304         | 0           | Same count on base data, but assumes customer_id never repeats across countries — order_id already does, so a new batch could mis-join | §5.4     |
| labels ↔ customers on the composite key **without** normalising           | 949,556         | −748        | Lowercase codes fail to match                                                                                                          | §5.4     |
| orders ↔ customers directly                                               | 239,305,431,196 | —           | orders has no customer_id; the only shared column is country_code, so every order pairs with every customer in its country             | §5.4     |

### Consequences for other PBIs

- PBI-04 / PBI-29: the shared cleaning functions normalise `country_code` (trim + upper-case) on every batch, including new interview batches.
- PBI-05 / PBI-30: joins use the composite keys and path above, with cardinality checks (e.g. pandas `validate="one_to_one"` / `"many_to_one"`) so a bad batch fails loudly instead of multiplying rows.
- PBI-09: RDS primary/unique keys should follow the same composite keys.
- PBI-28: validation rejects null or blank key parts and reports orphans.
- The labelled training dataset keeps only fully matched rows; orphans are counted and reported, not silently dropped.

### Open items handed to PBI-02 (not decided here)

- 444 labels without an order, 15 orders without a label, 14 labels without a customer — classify the cause.
- Several orphan IDs contain runs of 4 identical characters (e.g. `ff3eeee889`, `4beeee124a`, `e57aaaa864`) — possibly corrupted IDs; measure how common this is.
- Other data-quality items from the notebook §1–2 summary: mobile_verified mixed types, payment_method nulls and naming variants, date formats, num_items_ordered type.

# PBI-02 — Historical data-quality findings and approved cleaning decisions

Accountable owner: **Elan**. Cleaning implementation owner: **Veron (PBI-04)**.
Decision status: **Approved — Veron, 2026-11-18**.

The rules below were proposed in [Veron's review](https://github.com/onlyronnie/ST1519-CA1-SPBuy/pull/325#pullrequestreview-5951209452)
and accepted in [Elan's reply](https://github.com/onlyronnie/ST1519-CA1-SPBuy/pull/325#issuecomment-6970755345).
This status records agreement on the cleaning rules; it is separate from the PR's review and merge status.

## Scope and reproduction

Run `notebooks/02_quality.ipynb` from top to bottom using the original CSVs in
`data/raw/`. The checks live in `src/data/quality.py`; examples and every zero/non-zero
check are displayed in the notebook. Source files are never overwritten, cleaned,
resampled or silently pruned. CSV row numbers include the header (first data row = 2).

Diagnostic joins follow PBI-01's D-01: trim/upper-case country_code, orders ↔
labels on country_code + order_id, then labels ↔ customers on country_code + customer_id.
IDs are not repaired. The country-code cleaning rule is agreed below.
Notebook outputs retain the measured analysis and initial proposals. This manually
maintained register records the subsequent review decisions. Do not overwrite it
by regenerating an initial proposal with the analysis CLI.

## Measured input versions

| file | rows | columns | sha256 |
| --- | --- | --- | --- |
| customers_base.csv | 901312 | 9 | 501c06997d496e127d3e1b2c28d34b47dfe0dcf124f90abf83de60867f557c7e |
| orders_base.csv | 949889 | 8 | 934d9143861feac2c00aaa9bf782418e52959d13cfa7fd47b67ebf79f10e67f8 |
| labels_base.csv | 950318 | 4 | cde4cc62977ba48f4402a8bac756518fceb5e899cdbeb420a773936d376d5ce4 |

## Findings and decision register

Counts are affected **rows**, not unique entities. Checks overlap; do not sum them to obtain a dirty-row total. Duplicate checks count all involved rows. `rows_checked` records comparison coverage, not the number of affected rows.

| check_id | affected_rows | rows_checked | classification | approved_action | reason | owner | implementation_owner | decision_status |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| customers.missing.first_order_datetime | 712 | 901312 | Review | Keep rows and leave the date missing; any imputation occurs inside model training (PBI-06), not cleaning. | A missing source date must not be fabricated or silently cause row deletion. | Elan | Veron (PBI-04) | Approved — Veron, 2026-11-18 |
| customers.country_format | 390 | 901312 | Review | Trim outer whitespace and convert country_code to upper-case, following D-01. | Consistent country codes prevent false orphan records without changing identifiers. | Elan | Veron (PBI-04) | Approved — Veron, 2026-11-18 |
| customers.repeated_id_characters.customer_id | 1519 | 901312 | Heuristic only | No action on this pattern alone; retain the ID and record unchanged. | The pattern also occurs in matched IDs and is not evidence of corruption. | Elan | Veron (PBI-04) | Approved — Veron, 2026-11-18 |
| orders.missing.payment_method | 21501 | 949889 | Review | Keep the row and set the missing payment category to unknown. | Preserve the order and represent missingness without inventing a payment provider. | Elan | Veron (PBI-04) | Approved — Veron, 2026-11-18 |
| orders.missing.num_items_ordered | 1 | 949889 | Review | Keep rows and leave the item count missing; any imputation occurs inside model training (PBI-06), not cleaning. | Do not assume one item or silently remove a record because its count is missing. | Elan | Veron (PBI-04) | Approved — Veron, 2026-11-18 |
| orders.repeated_id_characters.order_id | 1545 | 949889 | Heuristic only | No action on this pattern alone; retain the ID and record unchanged. | The pattern also occurs in matched IDs and is not evidence of corruption. | Elan | Veron (PBI-04) | Approved — Veron, 2026-11-18 |
| labels.country_format | 301 | 950318 | Review | Trim outer whitespace and convert country_code to upper-case, following D-01. | Use the same country representation in all three files and future batches. | Elan | Veron (PBI-04) | Approved — Veron, 2026-11-18 |
| labels.repeated_id_characters.order_id | 1554 | 950318 | Heuristic only | No action on this pattern alone; retain the ID and record unchanged. | The pattern also occurs in matched IDs and is not evidence of corruption. | Elan | Veron (PBI-04) | Approved — Veron, 2026-11-18 |
| labels.repeated_id_characters.customer_id | 1671 | 950318 | Heuristic only | No action on this pattern alone; retain the ID and record unchanged. | The pattern also occurs in matched IDs and is not evidence of corruption. | Elan | Veron (PBI-04) | Approved — Veron, 2026-11-18 |
| orders.exceeds.refund_value | 199687 | 949889 | Review | Keep the row and flag refund_value above order_value; do not cap refunds or delete the row. | The comparison is a review flag; it does not prove that the source amount is corrupt. | Elan | Veron (PBI-04) | Approved — Veron, 2026-11-18 |
| orders.variants.collect_type | 85 | 949889 | Review | Trim and lower-case; retain delivery/pickup. Other values become unknown and are flagged. | Apply an explicit general category rule without merging distinct collection types. | Elan | Veron (PBI-04) | Approved — Veron, 2026-11-18 |
| orders.variants.payment_method | 123 | 949889 | Review | Trim and lower-case only; keep different payment providers separate. | Correct representation differences without inventing equivalence between providers. | Elan | Veron (PBI-04) | Approved — Veron, 2026-11-18 |
| customers.mobile_encoding | 165 | 901312 | Review | Map case-insensitively: true/yes/y/1 -> True; false/no/n/0 -> False; anything else -> missing and flag. | Use the explicit mapping agreed with Veron; do not guess an unrecognised encoding. | Elan | Veron (PBI-04) | Approved — Veron, 2026-11-18 |
| joins.orders_without_labels | 15 | 949889 | Review | Count and report per batch; exclude unmatched orders from the labelled training dataset. | Only fully matched rows enter labelled training; never invent is_fraud. | Elan | Veron (PBI-04) | Approved — Veron, 2026-11-18 |
| joins.orders_without_labels.country_mismatch | 1 | 15 | Review | Count and report the composite-key mismatch; exclude unmatched rows from labelled training and do not use an ID-only fallback. | An ID in another country does not establish the correct labelled order. | Elan | Veron (PBI-04) | Approved — Veron, 2026-11-18 |
| joins.labels_without_orders | 444 | 950318 | Review | Count and report per batch; exclude unmatched labels from the labelled training dataset. | Do not fabricate an order to satisfy a label reference. | Elan | Veron (PBI-04) | Approved — Veron, 2026-11-18 |
| joins.labels_without_orders.country_mismatch | 1 | 444 | Review | Count and report the composite-key mismatch; exclude unmatched rows from labelled training and do not use an ID-only fallback. | An ID in another country does not establish the correct labelled order. | Elan | Veron (PBI-04) | Approved — Veron, 2026-11-18 |
| joins.labels_without_customers | 14 | 950318 | Review | Count and report per batch; exclude unmatched records from the labelled training dataset. | Only fully matched order-label-customer rows enter labelled training; do not invent a customer. | Elan | Veron (PBI-04) | Approved — Veron, 2026-11-18 |
| joins.order_before_customer | 105 | 949101 | Review | Keep and flag the 105 baseline findings; in any batch, derived tenure is missing for rows with this chronology condition. | Uncertain chronology must not produce a fabricated or misleading tenure feature. | Elan | Veron (PBI-04) | Approved — Veron, 2026-11-18 |

## Join reconciliation

| relationship | keyed_left_rows | matched_left_rows | orphan_left_rows | missing_key_rows_excluded |
| --- | --- | --- | --- | --- |
| orders -> labels | 949889 | 949874 | 15 | 0 |
| labels -> orders | 950318 | 949874 | 444 | 0 |
| labels -> customers | 950318 | 950304 | 14 | 0 |

| rows | interpretation |
| --- | --- |
| 279054 | Reference-only customers are retained; absence of a labelled order alone is not an error. |

This reference count means no matching customer reference in labels, including labels whose order may be unmatched. It is separate from the fully joined eligible-order count.



### Repeated-character IDs among orphans

| relationship | orphan_rows | orphan_rows_with_repeated_id_pattern | orphan_rows_without_pattern |
| --- | --- | --- | --- |
| orders -> labels | 15 | 0 | 15 |
| labels -> orders | 444 | 9 | 435 |
| labels -> customers | 14 | 9 | 5 |

The same pattern also occurs in matched IDs. It may help prioritise inspection, but does not justify deleting a row or guessing a replacement ID.

## Refund inconsistency by country

| country_code | total_orders | refund_exceeds_order | percent_flagged |
| --- | --- | --- | --- |
| BD | 59560 | 17962 | 30.16 |
| MY | 360569 | 66845 | 18.54 |
| PH | 281211 | 49051 | 17.44 |
| PK | 184822 | 53454 | 28.92 |
| TH | 63727 | 12375 | 19.42 |

The agreed cleaning action is to retain and flag these amounts, with no capping or deletion.
The source meaning, currency/units and refund timing still need investigation; approving
the retain-and-flag rule does not establish that every flagged record is corrupt.

## Observed category representations

### customers.mobile_verified

| raw_value | rows | comparison_token | approved_representation |
| --- | --- | --- | --- |
| True | 900681 | true | True |
| False | 466 | false | False |
| yes | 165 | yes | True |

### orders.collect_type

| raw_value | rows | comparison_token | approved_representation |
| --- | --- | --- | --- |
| Delivery | 937730 | delivery | delivery |
| pickup | 12074 | pickup | pickup |
| delivery | 85 | delivery | delivery |

### orders.payment_method

| raw_value | rows | comparison_token | approved_representation |
| --- | --- | --- | --- |
| Online Banking | 103 | online banking | online banking |
| payment on delivery | 20 | payment on delivery | payment on delivery |

Apply the approved rules to all rows and to new batches: country codes use trim +
upper-case; collection and payment categories use trim + lower-case. Keep different
payment providers separate. A missing payment method becomes `unknown`; an unrecognised
collection category becomes `unknown` and is flagged. The mobile mapping is
case-insensitive: `true/yes/y/1` → True, `false/no/n/0` → False, anything else → missing + flag.

The 85 collection and 123 payment variant counts describe minority spellings in the
original profile, not the number of rows that the approved lower-case rule will change.



## Date formats, review answer and comparison coverage

**Answer to Veron's date-format question:** no ambiguous numeric day/month formats
were observed in these historical files. Both ambiguous-date checks returned **0**;
both unparseable-date checks also returned **0**. The ambiguous examples in the unit
tests are synthetic edge cases, not findings in the supplied CSVs.

| Field | Observed format | Explicit parsing format | Rows |
| --- | --- | --- | --- |
| first_order_datetime | YYYY-MM-DD HH:mm:ss | `%Y-%m-%d %H:%M:%S` | 900600 |
| first_order_datetime | Missing | Leave missing | 712 |
| order_date | YYYY/MM/DD | `%Y/%m/%d` | 949180 |
| order_date | YYYY-MM-DD | `%Y-%m-%d` | 200 |
| order_date | YYYY/Mon/DD (English abbreviated month) | `%Y/%b/%d` | 509 |

For PBI-04, parse using these explicit formats. An unparseable date becomes missing
and is flagged; do not guess a numeric day/month convention. Report any new format
in a later batch before adding an approved parsing rule.

| uniquely_linked_orders | comparable_dates | excluded_missing_invalid_ambiguous_dates | full_timestamp_comparisons |
| --- | --- | --- | --- |
| 949872 | 949101 | 771 | 0 |

Date-only orders are compared at calendar-day precision; a midnight placeholder must
not make a same-day order appear earlier than a customer's first-order timestamp.
Ambiguous numeric day/month dates are reported separately and excluded from this
comparison until their source convention is confirmed. Missing or duplicate join keys
are never matched arbitrarily. Repeated-character IDs are a review heuristic, not
proof of corruption. Refund/count inconsistencies are flagged rather than deleted or capped.
The 105 chronology findings are retained and flagged; derived tenure is missing for
those rows. Missing first-order dates and item counts remain missing in cleaning;
any learned imputation belongs inside model training under PBI-06.

## Approval evidence and hand-off

| Decision scope | Prepared by | Reviewer | Status | Date / evidence |
| --- | --- | --- | --- | --- |
| Cleaning rules for the non-zero quality findings, including retain/flag/no-action decisions | Elan | Veron | Approved — Veron, 2026-11-18 | [Veron's proposed rules and review](https://github.com/onlyronnie/ST1519-CA1-SPBuy/pull/325#pullrequestreview-5951209452); [Elan's agreement](https://github.com/onlyronnie/ST1519-CA1-SPBuy/pull/325#issuecomment-6970755345) |

PBI-04 implements these general rules for historical files and future batches.
Count and report orphans per batch and exclude unmatched records from the labelled
training dataset; never fabricate a missing entity or fraud label. Repeated-character
IDs alone require no repair or deletion. Approval of these handling rules does not
mean that unresolved source anomalies have been corrected.

### PBI-06 hand-off: refund timing and feature leakage

Keep `refund_value` for analysis. As required by Section B, exclude it from model
inputs because refund information may only be available after the order-review
prediction point. Shajesh owns recording and verifying prediction-time feature
availability in PBI-06. This document records that hand-off; it does not claim the
PBI-06 implementation is complete.

## PBI-04 implementation and verification

Implemented by **Veron**, 2026-11-19 · Issues #4 (PBI-04), #122, #123, #124.
This section records the implementation of the approved register above. It does not change any decision above it.

### Code and how to run it

- `src/data/clean.py`: `clean_batch()` applies every approved rule to one customers/orders/labels batch. `load_batch(data_dir, suffix)` reads `<file>_<suffix>.csv` as text. `check_schema()` stops a batch with a missing file or column. `join_checks()` applies the cross-file rules.
- Command line: `python -m src.data.clean --data-dir <folder> --suffix <suffix>`. Add `--out data/processed/<name>` to save the cleaned CSVs, `rejected.csv` and `clean_log.csv`.
- Tests: `tests/test_clean.py` (synthetic clean and dirty cases) and `tests/test_practice_batches.py` (the unchanged cleaner on every PBI-47 batch, checked against `tests/fixtures/batches/manifest.json`).
- `python -m unittest discover -s tests -v`: **30 tests OK** (2026-11-19).

### Register rule → implementation

| check_id | Implementation | Evidence in the log or output |
| --- | --- | --- |
| customers.country_format, labels.country_format | Trim + upper-case before keys and joins | `country_code.trim_upper` |
| *.repeated_id_characters.* | No action; IDs only lose outer spaces | `<id>.trim` |
| customers.missing.first_order_datetime | Kept missing | `first_order_datetime.missing` |
| orders.missing.payment_method | Set to `unknown` | `payment_method.missing` |
| orders.missing.num_items_ordered | Kept missing | `num_items_ordered.missing` |
| orders.exceeds.refund_value | Kept + `flag_refund_exceeds_order` | `refund_value.exceeds_order_value` |
| orders.variants.collect_type | Trim + lower-case; other values → `unknown` + `flag_collect_unknown` | `collect_type.trim_lower`, `collect_type.unknown` |
| orders.variants.payment_method | Trim + lower-case; providers kept separate | `payment_method.trim_lower` |
| customers.mobile_encoding | true/yes/y/1 → True, false/no/n/0 → False, else missing + `flag_mobile_unrecognised` | `mobile_verified.map`, `mobile_verified.unrecognised` |
| joins.orders_without_labels, joins.labels_without_orders, joins.labels_without_customers (+ country_mismatch) | Counted per batch with the D-01 composite keys; rows kept; excluded from labelled training by the PBI-05 join; no ID-only match | `joins.*` (reported) |
| joins.order_before_customer | Calendar-day comparison; order kept + `flag_order_before_customer` so PBI-06 leaves tenure missing | `joins.order_before_customer` |
| Date formats | Only the three approved `order_date` formats and `%Y-%m-%d %H:%M:%S`; anything else → missing + `flag_invalid_order_date` / `flag_invalid_first_order_datetime` | `order_date.invalid`, `first_order_datetime.invalid` |
| PBI-06 hand-off: refund_value | Kept in the cleaned orders; excluding it from model inputs belongs to PBI-06 | — |

### Additional safety behaviours (not in the register; 0 rows in the base data)

These handle problems the base files do not contain but a new batch could. They never delete valid data silently, invent a value or invent a label.

| Situation | Action | Reason |
| --- | --- | --- |
| Missing file or required column | `FatalBatchError`; whole batch rejected | Partial schemas cannot be cleaned safely |
| Blank key | Row rejected with CSV row number and reason | An ID is never invented |
| Exact duplicate row (compared after cleaning) | First copy kept, others dropped and counted | Copies that differ only in formatting are the same record |
| Same key with different values | All rows of that key rejected | Never pick one version arbitrarily |
| `is_fraud` not 0/1, or blank label `customer_id` | Label rejected | `is_fraud` is never invented |
| Non-number in a number column | Missing + `flag_invalid_number` | Do not guess a value |
| Negative number | Kept + `flag_negative_number` | Flag for review rather than delete |

Decision status: **Proposed — Veron, 2026-11-19**. Reviewer confirmation is requested in the PBI-04 pull request and will be recorded here when given.

### Base data run (2026-11-19)

Command: `python -m src.data.clean --data-dir data/raw --suffix base` on the input versions measured above.

| Rule | Cleaner | Register |
| --- | --- | --- |
| customers country_code trim + upper | 390 | 390 |
| labels country_code trim + upper | 301 | 301 |
| mobile_verified mapped (`yes` → True) | 165, 0 unrecognised | 165 |
| first_order_datetime kept missing | 712 | 712 |
| payment_method missing → `unknown` | 21,501 | 21,501 |
| num_items_ordered kept missing | 1 | 1 |
| refund_value > order_value, kept + flagged | 199,687 | 199,687 |
| order_date unparseable | 0 | 0 |
| orders without labels (country mismatch) | 15 (1) | 15 (1) |
| labels without orders (country mismatch) | 444 (1) | 444 (1) |
| labels without customers | 14 | 14 |
| order before customer, kept + flagged | 105 | 105 |
| Rows rejected / dropped | 0 / 0 | keys unique, labels all 0/1 |

Retained rows: customers 901,312 · orders 949,889 · labels 950,318. No row was deleted, resampled or relabelled. collect_type changed 937,730 rows and payment_method 312,710 rows because lower-casing alters every capitalised value, as noted in the category section above.

### Practice batches (PBI-47), same code

The same `clean.py` ran on every batch in `tests/fixtures/batches/` with only `--suffix` changed. Each result matches `manifest.json` (checked by `tests/test_practice_batches.py`).

| Batch | Rows in (customers / orders / labels) | Rejected | Dropped | Checked against the manifest |
| --- | --- | --- | --- | --- |
| practice_valid | 190 / 200 / 200 | 0 / 0 / 0 | 0 / 0 / 0 | 25 refund flags |
| practice_dirty | 190 / 200 / 200 | 0 / 0 / 0 | 0 / 0 / 0 | country 6 / 4 repaired; 6 mobile mapped, 2 unrecognised; 6 payment → `unknown`; 2 collect → `unknown`; 0 invalid dates |
| practice_missing_column | 19 / 20 / 20 | whole batch | — | `FatalBatchError` names `payment_method` and `is_fraud` |
| practice_invalid_rows | 95 / 100 / 101 | 1 / 2 / 6 | 0 / 0 / 0 | 1 invalid number, 1 negative, 1 invalid date; labels never invented |
| practice_unmatched | 92 / 100 / 99 | 0 / 0 / 0 | 0 / 0 / 0 | orphans 6 / 5 / 4, each including 1 country mismatch |
| practice_repeat | 68 / 72 / 70 | 0 / 0 / 0 | 0 / 2 / 0 | 2 exact duplicate order rows dropped |
| practice_perf | 19,048 / 20,000 / 20,000 | 0 / 0 / 0 | 0 / 0 / 0 | 453 payment → `unknown`; 15 dates kept missing |

### Hand-offs

- **PBI-05 (Elan):** join the cleaned frames on the D-01 keys. Orphans are already counted per batch; exclude them in the labelled join.
- **PBI-06 (Shajesh):** use `flag_order_before_customer` to leave tenure missing; exclude `refund_value` from model inputs; impute missing values inside training only.
- **PBI-09:** the cleaned tables add typed columns (dates, booleans, numbers) and the `flag_*` columns listed above.
- **PBI-28 / PBI-29:** reuse `check_schema()`, the rejected-row list and `clean_batch()` for every new batch.

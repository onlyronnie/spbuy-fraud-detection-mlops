# Order-review feature contract - PBI-06

Tasks: [#128](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/128),
[#129](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/129),
[#130](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/130).
Parent context: [PBI-06 (#6)](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/6).

## Prediction point and confirmation

**Review an order after placement and before fulfilment, using only information
available at that point.** Confirmed by Shajesh on 2026-11-21. Historical
source-timing validation remains separate from this prediction-point decision.

Current evidence and acceptance mapping are maintained in
[feature review readiness](feature_review_readiness.md), checked on 24 November
2026. The shared PBI-05 join and base/practice checks now exist; the original
implementation's missing-join inventory is superseded.

## Feature justification

The saved PBI-03 EDA reports order-value skew of 6.6204, reduced to 0.0917 by
log1p; item-count skew is 41.0421, with a maximum of 1,600. The log feature
compresses the observed amount range without learned clipping. Value per item
separates basket total from average item value. Neither rationale is a measured
claim of better fraud-model performance. Extremes remain in business storage.

## Source dictionary and timing audit

See [reproduced timing measurements](feature_timing_measurements.md) for the
base-data counts/date relationships, their denominators, and the distinction
between measured facts and unconfirmed snapshot/counter timing. These findings
do not enable additional predictors or confirm an export date.

The actual schema was inspected in `src/data/quality.py` COLUMNS,
`notebooks/03_eda.ipynb`, and the committed practice CSV headers. Orders contain
`country_code`, `order_id`, `collect_type`, `payment_method`, `order_value`,
`num_items_ordered`, `refund_value`, `order_date`. Customer and label fields
are listed below where excluded. A field name or snapshot is not timing proof.
The CA1 specification Appendix A1 (printed pages 10-11) defines these order
fields and states that order_value is in SGD. These definitions support the
review-time input roles below; they do not certify historical export versions.

| Candidate/output | Formula and source | Missing/boundary behavior | Timing evidence and decision |
| --- | --- | --- | --- |
| `log_order_value` | `log1p(order_value)` from cleaned orders | Zero -> zero; missing, nonnumeric, Boolean, negative or infinite amount -> NaN. Keep finite extremes. | Order amount is conceptually known at placement. Existing EDA proves the field and distribution, **not historical immutability**. Implemented candidate, pending source-owner verification that exported values represent the review-time amount. |
| `order_value_per_item` | `order_value / num_items_ordered` from the same cleaned order | Count must be a finite positive whole number; otherwise NaN. Zero amount / positive count -> zero. Nonfinite result -> NaN. No zero-denominator fabrication. | Basket amount and count are conceptually available after placement. Same historical-timing assumption as above. Candidate distinguishes basket size from average value per item; the specification defines order_value in SGD (Appendix A1). |
| `account_age_days` (deferred) | Calendar difference between `order_date` and `first_order_datetime`, with chronology handling | Not implemented; approved cleaning says leave tenure missing where `flag_order_before_customer` is true. | First-order timestamp lacks as-of provenance, order_date is only day-granular. No timezone/intraday decision is invented. Verify semantics before use. |
| `cancellation_rate_50d` (excluded) | Would require `num_cancelled_orders_last_50days / num_orders_last_50days` | Not implemented, including no guessed zero-history policy. | No snapshot/event cutoff or inclusion rule; cannot establish whether current/later events are included. |

## Requested source-feature assessment

| Source input | Availability assessment | Contract decision and missing values |
| --- | --- | --- |
| `payment_method` | Appendix A1: how payment was made, including payment on delivery. Use the selected method known at review, never payment completion/status. The schema and approved cleaning support the method category; historical exports must still be checked for later changes. | Include as raw cleaned category; no encoding here. Preserve cleaner's `unknown`; null/blank -> NaN. |
| `collect_type` | Appendix A1: collection method (delivery/self-pick-up). A review-time collection instruction, not actual fulfilment outcome. Verify historical exports preserve the instruction known at review. | Include raw cleaned category; preserve `unknown` and unseen nonblank values; null/blank -> NaN. |
| `country_code` | Appendix A1: order's two-letter country, also part of the verified composite order key. It identifies order jurisdiction rather than a later outcome. | Include the cleaned order's raw category (trim/upper occurs in PBI-04); null/blank -> NaN. Do not substitute an unverified customer snapshot value. |
| `mobile_verified` | Appendix A1 defines a True/False customer verification flag, but gives no verification time or as-of semantics. A customer may verify after an order. | Exclude. Need verification event timestamps (including reversals if applicable) or versioned snapshots proving state at each review point. |
| `num_associated_customers` | Appendix A1 defines a number of associated customers, without association definition, computation cutoff or as-of timestamp. Later links may affect historical values. | Exclude. Need association definition, link creation/removal timestamps and an as-of aggregation contract, or versioned snapshots demonstrably preceding review. |

Included categorical fields must come from the review-time order record. Source-owner
confirmation/version evidence is still needed before certifying historical training
validity; merely adding a field to this contract does not supply that evidence.
The customer fields remain excluded regardless of whether they appear in input.

Other exclusions are enforced by **returning only the five FEATURE_COLUMNS**;
the source frame is never returned as model input:

| Source fields | Reason |
| --- | --- |
| `is_fraud` | Target only, never predictor. |
| `refund_value`, `flag_refund_exceeds_order`, all refund-derived values | Outcome-time leakage. EDA reports all 104,422 fraud orders have zero refund; correlation does not prove review-time availability. |
| `num_orders_last_50days`, `num_cancelled_orders_last_50days`, `num_refund_orders_last_50days`, `total_payment_last_50days` and derived rates | No as-of timestamps or event membership. Snapshot content does not establish timing. |
| `num_associated_customers`, `mobile_verified` | Mutable customer attributes with no historical as-of evidence. |
| `first_order_datetime`, `order_date` | Not consumed by the two selected features. Tenure/time features deferred pending semantics. |
| IDs, other categories, cleaning flags, unknown extra columns | Not selected by this explicit five-column contract. Never silently pass future columns through. |

### Current/later-event investigation (#128)

Inspected customer schema contains aggregate totals but no snapshot time,
counter-as-of time, underlying cancellation/refund events, or event membership.
Therefore **no valid empirical current/later-event inclusion test can be run
from these fields alone**. This is an unresolved audit result, not evidence
that the counters are safe. Tests alter all these columns and verify model
feature output is unchanged. Obtain the aggregation specification and historical
event/as-of evidence before enabling any counter. No counters are enabled here.

### Assumptions awaiting confirmation/evidence

1. Source owner must establish that `order_value` and `num_items_ordered` in
   historical exports are the values available at order review, rather than
   revised/final values. The confirmed prediction point alone does not prove this.
2. Appendix A1 specifies SGD for order_value, resolving the unit question.
   No FX conversion is applied. Verify historical order categories represent
   the selected payment/collection method and order country at review time.
3. Counter windows, customer attribute as-of times, first-order semantics and
   date/timezone granularity remain unverified; excluded features stay excluded.

## Function contract and training boundary

`src/ml/features.py:build_features(frame)` accepts cleaned orders or the
verified PBI-05 joined frame. Missing source columns or duplicate column names
raise ValueError. Required inputs are `order_value`, `num_items_ordered`,
`payment_method`, `collect_type`, and `country_code`. It returns a new frame
with two float64 engineered columns followed by three object categorical columns,
preserving row count, order and index, including duplicate indices. Invalid
numeric values become NaN without inventing an imputation rule. Raw cleaned
categories are copied unchanged, except null/blank cells become NaN. Unseen
nonblank categories are retained without learning a vocabulary. Caller retains keys and
labels separately and must align them by index/verified order key.

The function performs no joins, fitting, outlier clipping, resampling, storage,
network requests or database writes. Do not write its transformed values over
the business columns in RDS. No RDS content or AWS resource was read or changed.
Any later connection must use environment variables or an ignored `.env`;
never log credentials. `.env` remains ignored by the existing repository rules.

No application training interface exists in the fetched tree (`src/models`
contains only `.gitkeep`). Accordingly #130's independent demonstration uses
the existing scikit-learn API **inside a test**, not new model infrastructure:
fit a ColumnTransformer with numeric median imputation + scaling and categorical
imputation + one-hot encoding on training rows only, then transform held-out
rows with a large sentinel and unseen category. Assertions check training
medians/means/categories and that transform leaves fitted state unchanged.
The demonstration uses the actual three categorical outputs: held-out-only
payment/collection/country values never enter the training vocabulary. It also
checks that categorical imputation statistics are learned from training only.
When a real training entry point exists, place learned preprocessing inside its
Pipeline and fit separately in each training fold. Never fit on validation/test.

## Task evidence and review status

See the [current acceptance matrix](feature_review_readiness.md) for #128-130,
base/practice checks, owner-reproduced RDS evidence and remaining review steps.
The training-only demonstration is not a claim that a production student model
has been trained. That downstream integration belongs to #164, which depends
on PBI-06. Keep the historical-export assumptions visible during model review.

## Verification

Run from the repository root:

```powershell
python -m unittest discover -s tests -p test_features.py -v
python -m unittest discover -s tests -p test_feature_preprocessing.py -v
python -m unittest discover -s tests -v
git diff --check
```

Verification on 2026-11-21: the full unittest command passed all **45 tests**
(30 existing, 15 feature/preprocessing tests), with pandas 3.1.1, NumPy 2.5.5
and scikit-learn 1.9.1 on Python 3.13. `git diff --check` passed.
Synthetic tests demonstrate behavior only; saved upstream notebook outputs were
inspected rather than rerun against original base files. No model evaluation
performance is claimed.

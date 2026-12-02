# Feature timing investigation - #128

## Summary

- Checked the three checksum-verified base files and 949,872 joined orders.
- Found 105 calendar-day contradictions; 14,273 same-day cases have unknown order times.
- Reproduced 154,284 repeat customers and the approximately 7.3% counter comparison with explicit populations.
- The snapshots do not establish an export date, counter cutoff or event membership.
- Retain the five documented order-derived inputs; exclude unverified customer fields, targets and refunds.

Measured on 2026-11-22 using shared cleaning and the merged PBI-05 join at
main `5eb6e28`; model input selection is unchanged from approved `4c01af7`.
The supplied teammate analysis was subsequently visible in the browser. Its
154,284 repeat-customer and approximately 7.3% claims were independently
checked below. Snapshot/export timing in that analysis is an inference, not
source-owner confirmation; suggestions to enable uncertain inputs with a
limitation disclaimer are not adopted.

## Reproduction and input identity

```powershell
python -m scripts.audit_feature_timing --data-dir <base-csv-directory>
```

The script refuses files whose hashes differ from the recorded base versions:

| File | SHA-256 |
| --- | --- |
| customers_base.csv | 501c06997d496e127d3e1b2c28d34b47dfe0dcf124f90abf83de60867f557c7e |
| orders_base.csv | 934d9143861feac2c00aaa9bf782418e52959d13cfa7fd47b67ebf79f10e67f8 |
| labels_base.csv | cde4cc62977ba48f4402a8bac756518fceb5e899cdbeb420a773936d376d5ce4 |

The actual measurement used the same script body with the base directory set
to the local Downloads folder, before parameterizing that path for teammates.
It exited successfully. Only aggregate results are published; no source rows,
files or credentials are committed. The script reads but never overwrites data.

## Measured facts, with denominators

| Measurement | Result | Population / interpretation |
| --- | ---: | --- |
| Cleaned source counts | 901,312 customers; 949,889 orders; 950,318 labels | Matches existing recorded base counts |
| Fully matched labelled orders | 949,872 | PBI-05 inner join; one row per order |
| Earliest/latest order_date | 2022-11-12 / 2023-05-11 | All cleaned orders; 0 missing dates; dates have day precision, not actual placement timestamps |
| Earliest first_order_datetime | 2012-03-25 12:53:43 | Nonmissing cleaned customer values |
| Latest first_order_datetime | 2023-05-10 20:59:37 | Nonmissing cleaned customer values; not an export timestamp |
| Missing first_order_datetime | 712 customer rows | Distinct source customer rows |
| Missing first_order_datetime after join | 771 order rows | Repeated customers can contribute multiple order rows; not 771 distinct customers |
| Customer first-order day after latest order day | 0 | Customer date normalized to calendar day versus 2023-05-11 |
| Order day before linked first-order day | 105 | Fully matched labelled orders; reproduces the chronology issue |
| Same order and first-order calendar day | 14,274 | Fully matched labelled orders |
| Same day with first_order_datetime later than order_date midnight | 14,273 | **Not evidence of 14,273 future events**: order_date has no intraday timestamp |
| Positive refund_value and is_fraud=1 | 0 of 104,422 fraud orders | Fully matched labelled orders; association alone is not timing proof |
| Positive refund_value and is_fraud=0 | 581,938 | Fully matched labelled orders, not the 949,874-row EDA population |
| num_orders_last_50days=0 | 57,350 customers / 43,944 joined order rows | Different populations; neither count identifies a snapshot cutoff |
| Cancelled/refund count exceeds order count | 0 / 0 customer rows | An arithmetic consistency check, not event-window validation |
| Snapshot/as-of/export/cutoff columns | None | Inspected customer schema lacks these timing fields |

The EDA's 949,874 order-label matches retain two orders without a customer;
the feature join keeps 949,872 fully matched rows. Do not compare refund counts
across these populations without accounting for those two excluded rows.

## Supplied analysis: specific claims checked

* **154,284 customers with multiple orders: reproduced** on 949,874
  order-label matches and on 949,872 fully matched orders. Counting all 950,318
  labels instead gives 154,380. The population must accompany the count.
* **Approximately 7.3%: reproduced** as 69,192 / 950,318 label rows =
  7.280931%, comparing each customer's source 50-day order counter with that
  customer's total labelled-order count in the file. Fourteen label rows have
  no matching customer counter and cannot be classified by this comparison;
  the percentage above uses all label rows as denominator. In the fully matched
  population, 69,174 / 949,872 = 7.282455%, using the all-label customer totals.
* **One source row per customer / repeated values across orders:** customer keys
  are unique under D-01. Joining one customer row to several orders repeats its
  fields by construction. This does not prove those attributes actually changed
  between orders, nor establish when that row's values were measured.
* **Order/date coverage:** November 2022-May 2023 and latest first-order date
  10 May 2023 are reproduced in the measurements above. They establish observed
  coverage, not an export date or the end of a 50-day counter window.
* **Export-time snapshot, later-event inclusion and current-order inclusion:**
  plausible hypotheses in the supplied analysis, but not confirmed by these
  counts. The 7.3% comparison also contrasts a 50-day measure with a longer
  observed-history total; inequality alone cannot identify the window cutoff.
  These fields remain excluded rather than enabled with a disclaimer.
* **Suggested account age:** not added. The task does not need it, and the 105
  calendar-day contradictions plus missing dates remain documented.

## Inferences and unresolved semantics

* A common customer snapshot is a possible explanation for the aggregate fields,
  but these values do not identify when it was produced. No export date is
  confirmed, including dates suggested by maxima or filename/batch membership.
* The maximum order date is an observed coverage boundary, not the end of a
  verified 50-day counter window. No current-order inclusion rule or counter
  cutoff is confirmed.
* The 105 calendar-day contradictions show a chronology problem under the
  documented field meanings. They do not determine whether the cause is a
  later snapshot, revised values, source errors or some other semantics.
* Comparing a full timestamp with a date implicitly treated as midnight creates
  apparent same-day ordering. That cannot resolve before/after review or
  fulfilment. No timezone/intraday ordering assumption is introduced.
* Zero histories and internally consistent counts do not prove counters were
  available at each historical order's prediction point.

## Predictor policy (unchanged)

Continue excluding `is_fraud`, `refund_value`, refund-derived flags, all
unverified 50-day counters/rates, `mobile_verified`, `num_associated_customers`
and first-order tenure from predictors. No potentially leaking field is added
with a disclaimer, and `account_age_days` is not needed for this investigation.
The two engineered order-value features and three raw order categories retain
their existing contract and historical-export timing limitations.

## #128 acceptance assessment

**Ready for teammate review; not Complete.** The deliverable is a documented
availability investigation and conservative input policy, not recovery of
unavailable timestamps or proof of timing for excluded predictors. This
assessment supersedes the earlier interpretation that data-owner confirmation
of every excluded counter was a prerequisite to review.

| Actual task requirement | Evidence / disposition |
| --- | --- |
| State the order-review point; Shajesh confirms before training | After placement and before fulfilment, using only information then available; confirmed by Shajesh on 2026-11-21. No new confirmation or model training is claimed. |
| Dictionary with formulas, sources and timing evidence | `features.md` defines the two numeric formulas and three raw order categories. Appendix A1 identifies their source roles; measurements above provide dated empirical evidence with explicit populations. |
| Exclude is_fraud and refund_value; investigate current/later-event inclusion | Both fields and refund-derived flags are excluded. Dates, chronology contradictions, zero histories, arithmetic consistency and absent as-of metadata were checked. Counter timing is indeterminate, so no unverified counter is a predictor. An indeterminate investigation is not recorded as a successful proof of safety. |
| Assess historical feature availability; exclude unverified counters and record why | Retained order fields are assessed below using documented order semantics and explicit assumptions. Unverified customer snapshots are excluded, with reasons. Batch membership is never treated as order-time proof. The ticket does not require enabling those fields or proving timing for excluded inputs. |
| Link files/PR/evidence and request teammate review | Follow-up PR #333 and #128 contain measurements, sources, limitations and review request. Completion awaits actual teammate review. |

### Retained order fields: evidence versus assumption

* **Evidence:** Appendix A1 describes details of placed orders: order value in
  SGD, item count, collection method, payment method and country. Amount/count
  support `log_order_value` and `order_value_per_item`; the three categories
  remain raw until training-only encoding. Country comes from the order record.
* **Timing basis:** at the confirmed post-placement/pre-fulfilment review point,
  these fields represent the order being reviewed. Payment method means the
  selected method, including payment on delivery, not a later settlement result;
  collection type means the instruction, not actual fulfilment outcome.
* **Assumption/limitation:** historical exports are treated as representing those
  order details. Source revision history is unavailable, so historical
  immutability is not independently confirmed. This assumption is explicit for
  teammate review; it does not turn a customer snapshot into a verified input.

No export date, 50-day counter cutoff, lecturer confirmation or customer
prediction-time availability is asserted. Optional data-owner clarification
could resolve the excluded fields' semantics in future, but those fields stay
excluded and clarification is not a blocker to reviewing this audit. No
`account_age_days` is added. Reviewer approval remains distinct from these
measurements and this readiness assessment.

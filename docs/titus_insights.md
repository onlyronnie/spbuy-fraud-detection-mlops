# Titus: three business insights, charts and interpretations (PBI-40, PBI-41, PBI-42)

Owner: **Titus** · Tasks: #251, #263, #276 (T03 of each insight) · Code: `src/analytics/titus/query_1.py`, `query_2.py`, `query_3.py` (merged in #382 to #384), run together by the Prefect flow (#385, #386).

All figures were read **live from the RDS view `labelled_orders`** (database `spbuy`, 949,872 labelled orders) on **29 Nov 2026**. The charts and summary texts in `docs/evidence/titus_insights/` were produced by those same modules from one combined read (`src/analytics/titus/combined_read.py`, 28 s). Nothing was typed in by hand: each `*_summary.txt` is the module's own report.

**Regenerate from current data:** run the Prefect flow (`python -m src.analytics.titus.prefect_flow`, then trigger the deployment; every run writes charts and tables to `outputs/titus/runs/<timestamp>_<run name>/`), or one module on its own, for example `python -m src.analytics.titus.query_2`.

**Caution that applies to all three.** The customer columns used here (`mobile_verified` and the 50-day order, cancellation and refund counts) come from the customer snapshot, which has no date, so nobody has shown they were known when an order was placed. These results are for analysis and review decisions, not for model features (the PBI-06 feature set excludes them for that reason).

## 1. Verified against unverified customers (PBI-40, #251)

**Question:** which country and payment_method groups have the largest fraud-rate gaps between verified and unverified customers?
**Chart:** [query_1_gap_heatmap.png](evidence/titus_insights/query_1_gap_heatmap.png) (heatmap of unverified minus verified fraud rate in percentage points, with the number of unverified orders in each cell; grey hatched cells have fewer than 30 unverified orders and are not ranked). Text: [query_1_summary.txt](evidence/titus_insights/query_1_summary.txt).

| Customers | Fraud / orders | Fraud rate |
| --- | ---: | ---: |
| Verified | 104,348 / 949,233 | 11.0% |
| Unverified | 74 / 639 | 11.6% (0.07% of orders) |

**Interpretation (two factors: country and payment method).** Verification on its own tells us almost nothing: 99.9% of orders come from verified customers and the overall rates are 11.0% against 11.6%. Only 7 of 44 country and payment groups have enough unverified orders to judge (at least 30 unverified and 100 verified), and only one of them has a gap that is clearly more than noise (the lower bound of the unverified rate's 95% interval is above the verified rate). That group is **Pakistan with payment on delivery: 43.0% fraud for 79 unverified orders (34 fraud) against 26.7% for 93,010 verified orders, +16.3 percentage points**. The same payment method gives +6.5 points in the Philippines and -1.4 in Malaysia, so the signal belongs to the combination, not to payment on delivery everywhere.

**Decision for Trust & Safety:** send unverified payment-on-delivery orders from Pakistan to manual review (HIGH priority). Keep watching Philippines payment on delivery (+6.5 points, 35 unverified orders), which is not yet ranked. **Size of the decision:** it rests on 79 orders in the whole base data, about 0.4 a day, so the review queue is tiny; re-run the flow as new batches arrive before adding other groups.

## 2. Past cancellation rate against order value (PBI-41, #263)

**Question:** is the past cancellation rate linked with fraud rate across order_value bands?
**Chart:** [query_2_cancel_value.png](evidence/titus_insights/query_2_cancel_value.png) (fraud rate per order-value band, one bar per cancellation group, order counts above the bars, dashed line = overall 10.0%; hatching would mark groups under 100 orders, and none is that small). Text: [query_2_summary.txt](evidence/titus_insights/query_2_summary.txt).

| Past cancellation rate | Fraud / orders | Fraud rate |
| --- | ---: | ---: |
| 0% | 60,384 / 645,453 | 9.4% |
| 0 to 5% | 10,013 / 142,501 | 7.0% |
| 5 to 15% | 11,519 / 87,099 | 13.2% |
| over 15% | 8,900 / 30,875 | **28.8%** |

**Interpretation (two factors: cancellation rate and order value).** Both factors matter and they add up. Fraud rises steeply once more than 15% of a customer's recent orders were cancelled, and the link holds in **5 of 5** order-value bands (for example 31.5% against 11.6% at 3 SGD or less, and 34.1% against 18.2% above 20 SGD). Order value is a second, smaller factor: across all cancellation groups, orders above 20 SGD have a fraud rate of 18.9%, and still 18.2% among customers with no cancellations (the first bar of the last group in the chart), against 8.2% to 12.3% in the cheaper bands. The two factors together make the riskiest group (34.1%, 659 orders). Mild cancellation (0 to 5%) is slightly safer than none (7.0% against 9.4%), so it should not trigger a review. 43,944 orders (customers with no orders in 50 days, so no rate) are left out.

**Decision for Trust & Safety:** review orders from customers whose cancellation rate is above 15%. The script's 2x-overall rule with a 30,000-order cap puts **27,771 orders in the queue, catching 8,134 fraud: a 29.3% hit rate**. The percentages of the whole depend on the population, so both are given. **Population used by this analysis** (905,928 orders with 90,816 fraud cases, after the 43,944 exclusions below): the queue is **3.1% of orders and 9.0% of fraud**. **Whole base data** (949,872 orders with 104,422 fraud cases, including the 43,944 excluded orders, which hold 13,606 fraud cases that this analysis cannot rank): about **2.9% of orders and 7.8% of fraud**. The exclusions are customers with no orders in the last 50 days (no cancellation rate) or with missing or invalid values. The report also lists what the cap leaves out (cancel over 15% with 10 to 20 SGD, 24.7%, and cancel 5 to 15% above 20 SGD, 23.3%). The 30,000-order capacity is an assumption, not a measured analyst capacity.

## 3. Past refund frequency against payment method (PBI-42, #276)

**Question:** how does previous refund-request frequency relate to fraud rate by payment_method?
**Chart:** [query_3_refund_payment.png](evidence/titus_insights/query_3_refund_payment.png) (fraud rate per payment method, one bar per refund band, order counts above the bars, dashed line = overall 11.0%; methods under 5,000 orders are not drawn but stay in the table and the review rule). Text: [query_3_summary.txt](evidence/titus_insights/query_3_summary.txt).

| Past refund requests | Fraud / orders | Fraud rate |
| --- | ---: | ---: |
| 0 | 76,368 / 648,825 | 11.8% |
| 1 | 11,041 / 149,261 | 7.4% |
| 2 to 3 | 7,518 / 91,016 | 8.3% |
| 4 or more | 9,495 / 60,770 | **15.6%** |

**Interpretation (two factors: refund history and payment method).** Refund history is a weak signal on its own: it is not a steady rise (one refund is the safest group), and only customers with **4 or more** refunds are clearly riskier. That holds in 9 of the 13 payment methods. **Payment method is the stronger factor**: jazzcash wallet reaches 52.3% fraud even with no refunds (1,064 of 2,035 orders) and antfinancial bkash is at 29.2% to 31.2%, while cybersource stays between 2.0% and 5.5%. So refund count helps most when read together with the payment method.

**Decision for Trust & Safety:** review orders in the groups at or above the threshold of **21.99%** (2x the overall rate of 10.99%, at least 100 orders): jazzcash wallet at every refund level, antfinancial bkash at 0 and 4+ refunds, and "no payment" with no refunds. **7 groups, 15,285 orders (1.6% of the 949,872 orders) catch 5,069 fraud: a 33.2% hit rate and 4.9% of the 104,422 fraud cases.** No orders are excluded in this analysis, so these denominators are the whole base data. **Generic creditcard with no refunds is just above the threshold, not exactly at it:** 9,601 fraud / 43,648 orders = 21.996% (shown as 22.0% in the chart, 22.00% in the report) against a threshold of 21.987%. It qualifies, but its 43,648 orders would take the queue far over the 30,000-order cap, so the cap leaves it out. The chart prints this exact rate inside every bar that is a review-rule group, so each can be matched to the report line. Do not use refund count alone as a rule.

## Evidence in this folder

| File | What it is |
| --- | --- |
| `query_1_gap_heatmap.png`, `query_1_summary.txt` | insight 1 chart and the module's report |
| `query_2_cancel_value.png`, `query_2_summary.txt` | insight 2 chart and the module's report |
| `query_3_refund_payment.png`, `query_3_summary.txt` | insight 3 chart and the module's report |
| `query_1_table.csv`, `query_2_table.csv`, `query_3_table.csv` | the exact aggregate tables the charts are drawn from (counts, fraud counts and rates), so any bar can be checked |

Charts 2 and 3 were corrected after review: the legends were moved outside the plot (no count label is covered), sparse bars have a black hatching edge, and review-rule groups now print their exact fraud rate inside the bar. The reports name the denominators of their percentages and show two decimals for the review threshold and the group rates.

# Shajesh Decision Tree V1 diagnosis and proposed V2

Tasks #180/#181; prepared 25 November 2026 for student and teammate review.
Selection predictions are from the locked training-only
threshold; no retuning or final-test inspection occurs in this diagnosis.

## Errors on the common selection reference

Precision 0.277205, recall 0.628410, F1 0.384708.
35,811 orders are flagged; 25,884 are false positives.
These counts do not establish actual analyst capacity.

| Country | Rows | Fraud rows | Precision | Recall | False positives | False negatives |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| BD | 9,101 | 2,741 | 0.3135 | 0.9821 | 5,895 | 49 |
| MY | 53,792 | 2,134 | 0.5772 | 0.1279 | 200 | 1,861 |
| PH | 41,850 | 3,575 | 0.3380 | 0.0134 | 94 | 3,527 |
| PK | 27,670 | 6,740 | 0.2568 | 0.9909 | 19,329 | 61 |
| TH | 9,621 | 607 | 0.3910 | 0.3871 | 366 | 372 |

MY and PH account for 5,388 of the 5,870 false negatives; BD and PK account for
25,224 of the 25,884 false positives. The tree satisfies the global recall rule,
but country-level error trade-offs remain poor. Removing countries or changing
country thresholds using these selection results is not authorised.

Country accounts for about 73.5% of fitted impurity importance. This in-sample
statistic suggests reliance on broad country splits; it is neither a causal
explanation nor an independent measure of generalisation. The tree's limited
partitions may miss within-country monetary/category interactions. This is a
hypothesis for training-only investigation, not proof of the cause of each error.

## Proposed V2 experiment, not yet fitted

After the V1 team review, test a small bounded Random Forest to assess whether
averaging trees and feature subsampling improve within-country discrimination
and false-positive burden. Start with a declared, small 8–16 tree range and
bounded depth/leaf size; benchmark training-fold cost before finalising the
reviewed experiment plan. Do not assume parallelism or a small forest guarantees
the complete ETL fits 180 seconds. If the training budget is unsuitable, document
that result and review the plan rather than hide it or omit mandatory models.

Keep the five safe features, frozen grouping and common selection reference.
Select settings/threshold inside training folds; lock the candidate before the
selection comparison. Report precision, recall, F1, confusion counts and runtime
for both versions. Retain below-floor or slower results honestly. No new feature,
country-specific threshold, recall-floor change or final-test release is approved
by this proposal. V1 review and an actual training budget are still needed.

Ten highest-confidence error examples remain private in
artifacts/shajesh/tree_v1/diagnostics/private_error_examples.csv. Aggregate
slices, prediction hash and feature importance are recorded in
docs/evidence/shajesh_v1_diagnostics.json. This evidence is available for real
student review; no meeting or approval is claimed.

## Reproduce

```powershell
python -m scripts.diagnose_shajesh_v1 --result artifacts/shajesh/tree_v1/run1/result.json --output-dir artifacts/shajesh/tree_v1/new-diagnosis
python -m unittest discover -s tests -p test_v1_diagnostics.py -v
```

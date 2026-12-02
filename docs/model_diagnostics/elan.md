# PBI-24 — Elan V1 error diagnosis

Owner: **Elan** · Issues: #31 (PBI-24 Elan), #176 (T01) · Model: `elan-hgb-v1` (#359)
Status: **Ready for review (2026-11-26).**

Command: `python -m scripts.diagnose_elan_v1 --data-dir data/raw --reference-dir <refs> --evaluation-config config/model_evaluation.json`
Evidence: `docs/evidence/elan_v1_diagnostics.json`. Per-order error examples stay in `data/processed/diagnostics/` (Git-ignored).

## Data used

- **Training only:** out-of-fold scores on `base_train_v1` (665,486 orders, 5 customer-grouped folds, V1's threshold 0.5744).
- **The selection split was not read again.** Its single V1 result is quoted below. This keeps the V2 comparison on the selection split fair, because no extra look happens.
- **The final test was not read.**

| | Recall | Precision | F1 | TP | FP | FN | TN |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Training OOF | 0.608 | 0.289 | 0.391 | 44,393 | 109,418 | 28,663 | 483,012 |
| Selection (quoted from #359) | 0.607 | 0.291 | 0.393 | 9,589 | 23,388 | 6,208 | 102,849 |

## Where the errors are

| Country | Orders | Fraud rate | Flagged | Recall | Precision | Missed fraud | False alarms |
| --- | --- | --- | --- | --- | --- | --- | --- |
| MY | 252,674 | 3.9% | 1.0% | **0.136** | 0.539 | 8,473 | 1,143 |
| PH | 197,029 | 8.4% | 2.0% | **0.045** | 0.184 | 15,787 | 3,269 |
| PK | 129,653 | 24.7% | **82.4%** | 0.926 | 0.277 | 2,363 | 77,218 |
| TH | 44,640 | 6.0% | 6.3% | 0.382 | 0.362 | 1,641 | 1,788 |
| BD | 41,490 | 29.1% | **90.8%** | 0.967 | 0.310 | 399 | 26,000 |

- **False alarms:** 103,218 of 109,418 (94%) are PK or BD orders. V1 flags almost every order from those two countries.
- **Missed fraud:** 24,260 of 28,663 (85%) are MY or PH orders. V1 almost never flags those two countries.
- **Missed fraud is not "nearly caught":** the median missed fraud scores 0.41 against a threshold of 0.57. Only 31% are within 0.1 of the threshold.
- Payment methods follow the same pattern, because several are used in only one country (100% of their orders):
  - **Almost always flagged:** bKash (BD) has 97% recall, and JazzCash (PK) has 99%.
  - **Almost never flagged:** GCash (PH) has 4.7% recall, and online banking (MY) has 15.7%.
  - So payment method mostly repeats the country signal instead of adding new information.

## Weakness (evidence-based)

**V1 mostly ranks orders by country, not by fraud.** Ranking quality inside each country is weak:

| Country | AUC within the country (0.5 = random) |
| --- | --- |
| PH | **0.602** |
| PK | 0.675 |
| MY | 0.677 |
| BD | 0.684 |
| TH | 0.749 |
| All orders | 0.786 |

The overall AUC (0.786) is higher than every country's own AUC. The extra comes from knowing which countries have more fraud.
So V1 reaches recall 0.60 mainly by flagging whole high-fraud countries.

**The obvious fix fails.** Separate thresholds per country (each reaching recall 0.60), estimated honestly by choosing on 4 folds and checking on the 5th:

| | Recall | Precision | Orders flagged | False alarms |
| --- | --- | --- | --- | --- |
| V1 (one threshold) | 0.608 | **0.289** | **23.1%** | 109,418 |
| One threshold per country | 0.601 | 0.163 | 40.5% | 225,534 |

It is fairer across countries, but precision drops sharply, because the model cannot separate fraud well inside MY and PH.
PBI-25 also says threshold-only changes do not count as a V2. So the fix must improve **ranking within each country**.

## Proposed V2 improvement (one change)

**Give the model room to learn country-specific patterns:** `max_leaf_nodes` 31 → 127.

Everything else stays as in V1: the same 5 inputs, seed 42, folds, worst-fold threshold rule and other settings.

Why this change:
- With 31 leaves per tree, the early splits are spent on country and payment method, the strongest base-rate signals.
- More leaves let each tree also split on value and collect type **inside** a country, which is where V1 is weak.
- It is a settings change, which PBI-25 allows, and it uses only PBI-06 inputs.

Not chosen:
- **Date features** (for example the order's day of week) are deferred in PBI-06. They would need Shajesh's approval as the PBI-06 owner first.
- **Customer history** is excluded by PBI-06.

**How V2 will be judged (fixed now, before V2 is trained):**
1. On the same training folds: precision at recall 0.60 must beat V1's **0.289**, and PH within-country AUC must beat **0.602**.
2. Only then, one scoring on `base_selection_val_v1`, compared with V1's 0.607 / 0.291 / 0.393.
3. If V2 is not better, it is still reported as it came out. V1 stays the candidate, and the floor is never lowered.

## Outcome (added 2026-11-26, PBI-25)

The proposed change (`max_leaf_nodes` 127) **failed both rules on training folds**: precision 0.2864, PH AUC 0.596.
The opposite direction (`min_samples_leaf` 200) passed narrowly and became V2. The selection split was used once, for V2 only.
V2 is practically equal to V1, which confirms the weakness is in the inputs, not the settings. See `docs/elan_v2.md`.

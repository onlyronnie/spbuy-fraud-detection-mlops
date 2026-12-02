# PBI-24 — Titus V1 error diagnosis

Owner: **Titus** · Model: `titus-mlp-v1` (PBI-19), MLflow run `b8692357c4324d5282c8026170174836`
Date: 26 November 2026 · Written **before** V2 was trained.

Command: `python -m scripts.diagnose_titus_v1 --data-dir data/raw --reference-dir <refs> --output docs/evidence/titus_v1_diagnostics.json`

## Data used

- **Training only:** `base_train_v1`, 665,486 orders, out-of-fold scores from 5 customer-grouped folds, V1's threshold 0.14954.
- The selection split was **not read again**; its single V1 result is quoted. The final test was not read.

| | Recall | Precision | F1 | TP | FP | FN | TN |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Training out-of-fold | 0.610 | 0.286 | 0.389 | 44,565 | 111,328 | 28,491 | 481,102 |
| Selection (quoted from PBI-19) | **0.594** | 0.294 | 0.394 | 9,381 | 22,492 | 6,416 | 103,745 |

## Where the errors are (training out-of-fold)

| Country | Orders | Fraud rate | Flagged | Recall | Precision | Missed fraud | False alarms | AUC within country |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| MY | 252,674 | 3.9% | 1.3% | 0.144 | 0.433 | 8,400 | 1,846 | 0.664 |
| PH | 197,029 | 8.4% | 1.3% | **0.030** | 0.197 | 16,027 | 2,038 | **0.598** |
| PK | 129,653 | 24.7% | 84.5% | 0.937 | 0.274 | 2,008 | 79,582 | 0.673 |
| TH | 44,640 | 6.0% | 7.2% | 0.391 | 0.323 | 1,617 | 2,179 | 0.747 |
| BD | 41,490 | 29.1% | 89.9% | 0.964 | 0.312 | 439 | 25,683 | 0.679 |

- 95% of false alarms (105,265 of 111,328) are PK or BD orders; 86% of missed fraud (24,427 of 28,491) is MY or PH.
- AUC over all orders is 0.783, higher than in most single countries: much of the ranking is "which country".
- Missed fraud is mostly not borderline: median score 0.080 against a threshold of 0.150; 14% are within 0.03 of it.

## Weakness chosen: V1 does not reliably reach the recall floor

The same V1 design, refitted on all training rows with five different random seeds, at the same threshold:

| Seed | Recall | Precision | Orders flagged |
| --- | --- | --- | --- |
| 42 (V1) | **0.5962** | 0.2937 | 22.3% |
| 43 | 0.6020 | 0.2903 | 22.8% |
| 44 | **0.5918** | 0.2957 | 22.0% |
| 45 | **0.5942** | 0.2947 | 22.1% |
| 46 | 0.6011 | 0.2924 | 22.6% |

Recall ranges over about 0.010 and straddles 0.60. **Whether this design passes the floor depends on the seed**,
because one small network trained for 15 passes ends up with slightly different score levels each time.
The threshold was taken from other fitted networks (the fold models), and the 0.01 margin is no larger than
this noise. V1's selection recall of 0.594 is consistent with that.

Picking a "lucky" seed would not fix anything and is not done.

## Proposed V2 improvement (one change in training strategy)

**Average five networks** (seeds 42 to 46) instead of using one. Same inputs, network settings, folds, seed
list, recall target (0.61) and threshold rule. The threshold comes from out-of-fold scores of the same
five-network average, so it is set on the same kind of model that is saved.

Expected: averaging cancels much of the seed-to-seed noise, so the threshold should transfer; ranking may
improve slightly.

**How V2 is judged (fixed now, before training it), on training data:**
1. Out-of-fold precision at recall 0.61 is at least V1's **0.2859**.
2. The saved model, refitted on all training rows, reaches recall of at least **0.60** at its threshold (V1: 0.5962).

Then it is scored **once** on `base_selection_val_v1` and compared with V1's 0.594 / 0.294 / 0.394, and reported
whatever the result.

## Not addressed by this V2

The country weakness (PH recall 3%) comes mainly from having only five order-review inputs. Teammates found the
same with their models. A per-country threshold is a threshold-only change, which PBI-25 does not accept.

## Outcome (added 26 November 2026, PBI-25)

Both judging rules passed (out-of-fold precision 0.2866; refit recall 0.6078). On the selection split V2 has
recall 0.6055 and precision 0.2897, so it meets the floor that V1 missed. Ranking quality is almost unchanged.
See `docs/titus_v2.md`.

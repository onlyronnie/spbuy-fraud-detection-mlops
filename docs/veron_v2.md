# PBI-25 — Veron V2 and the V1 comparison

Owner: **Veron** · Issues: #34 (PBI-25 Veron), #182 (T01), #183 (T02), #184 (T03), #196 (T04)
Status: ready for review (2026-11-26). Builds on V1 (#364) and the diagnosis (#366, `docs/model_diagnostics/veron.md`).

| Piece                          | File                                                                            |
| ------------------------------ | ------------------------------------------------------------------------------- |
| V2 entry point                 | `src/ml/models/veron_v2.py` (`train(request)`; commands `choose-c` and `train`) |
| C search (training folds only) | `docs/evidence/veron_v2_c_search.json`                                          |
| V1 vs V2 comparison (T02)      | `src/ml/models/veron_compare.py`                                                |
| MLflow log / read check        | `src/ml/models/veron_mlflow.py`                                                 |
| Tests                          | `tests/test_veron_v2.py` (15), `tests/test_veron_compare.py` (2)                |

## 1. What changed from V1, and why

**Weakness found in PBI-24:** V1 (logistic regression) gives each clue one weight and adds them up, so a
clue has to mean the same thing in every country. It got each country and each payment method about right
on its own, but combinations wrong (credit card: MY 200 real fraud vs 134 expected, PH 415 vs 524), and
ended up flagging mainly by country: 91% of its flags were PK/BD orders.

**V2 changes (everything else is copied from V1):**

1. **Combined clues** (the main change), built inside the pipeline from the same five PBI-06 inputs and
   one-hot encoded: **country × payment method** (e.g. `MY|credit card`) and **country × order-value
   decile** (e.g. `PH|v9`). The decile edges are learned from the training rows only (SGD 1.78, 2.74, 3.66,
   4.58, 5.51, 6.46, 7.69, 9.60, 13.34). This adds 94 columns (122 in total; V1 had 28).
2. **Regularisation strength C = 0.1**, chosen once on the 5 customer-grouped training folds (section 2),
   then fixed so ETL retraining does not repeat the search.
3. **Threshold with a safety margin:** the lowest training fold must still reach recall 0.60 (V1 only
   required the 5 folds together to reach it, and 3 of them fell below). This supports change 1; on its own
   it would not count as a V2.

**Unchanged:** logistic regression, the five inputs, V1's preprocessing reused as-is (median imputation
with missing flags, log of value per item, scaling, one-hot), `class_weight="balanced"`, seed 42, the
same customer-grouped folds, the PBI-18 split and the selection reference. Like V1, the saved file is a
`ThresholdedModel`, so `predict()` applies the model's own threshold.

**Pass rule, fixed before V2 was trained** (`veron.md` section 4): selection recall ≥ 0.60 **and**
precision above V1's 0.268.

## 2. How C was chosen (training folds only)

Out-of-fold precision at each C's worst-fold threshold; the selection split was not opened.

| C         | 0.01   | 0.03   | **0.1**    | 0.3    | 1.0    |
| --------- | ------ | ------ | ---------- | ------ | ------ |
| Precision | 0.2779 | 0.2786 | **0.2788** | 0.2788 | 0.2785 |
| Recall    | 0.6057 | 0.6063 | 0.6070     | 0.6068 | 0.6077 |

The whole grid spans less than 0.001 precision, so C matters little; V2's gain comes from the combined clues.

## 3. V1 vs V2 on `base_selection_val_v1`

|                              | V1                  | V2         | V2 − V1     |
| ---------------------------- | ------------------- | ---------- | ----------- |
| Precision                    | 0.2684              | **0.2794** | +0.0110     |
| Recall                       | 0.5983 (below 0.60) | **0.6059** | +0.0076     |
| F1                           | 0.3706              | **0.3825** | +0.0119     |
| TP (fraud caught)            | 9,452               | 9,572      | +120        |
| FP (false alarms)            | 25,766              | 24,682     | −1,084      |
| FN (fraud missed)            | 6,345               | 6,225      | −120        |
| TN                           | 100,471             | 101,555    | +1,084      |
| Orders flagged               | 24.8%               | 24.1%      | −0.7 points |
| Threshold                    | 0.5918              | 0.5949     |             |
| Training time (665,486 rows) | 20.3 s              | 25.8 s     |             |

**V2 passes the pass rule.** It flags fewer orders yet catches more fraud: of the orders it flags, 27.9% are
fraud, against 26.8% for V1.

## 4. Did V2 fix the diagnosed weakness?

| Country | Orders | Fraud rate | Recall V1 → V2    | Flagged V1 → V2 | False alarms V1 → V2 | Missed V1 → V2    |
| ------- | ------ | ---------- | ----------------- | --------------- | -------------------- | ----------------- |
| BD      | 9,101  | 30.1%      | 0.980 → 0.985     | 95.3% → 94.6%   | 5,988 → 5,910        | 55 → 42           |
| PK      | 27,670 | 24.4%      | 0.922 → 0.921     | 84.2% → 82.0%   | 17,084 → 16,490      | 525 → 533         |
| PH      | 41,850 | 8.5%       | 0.118 → **0.069** | 7.0% → 4.1%     | 2,500 → 1,467        | 3,153 → **3,328** |
| TH      | 9,621  | 6.3%       | 0.129 → **0.409** | 1.7% → 8.7%     | 88 → 591             | 529 → **359**     |
| MY      | 53,792 | 4.0%       | 0.024 → **0.080** | 0.3% → 0.7%     | 106 → 224            | 2,083 → **1,963** |

Combinations the diagnosis pointed at (selection orders, recall V1 → V2):

| Combination            | Orders | Fraud rate | Recall V1 → V2                         | Diagnosis said                      |
| ---------------------- | ------ | ---------- | -------------------------------------- | ----------------------------------- |
| TH generic creditcard  | 593    | 15.3%      | 0.066 → **0.560**                      | more fraud than V1 expected (2.58×) |
| MY credit card         | 4,640  | 4.3%       | 0.005 → 0.055                          | more fraud than V1 expected (1.50×) |
| PH credit card         | 8,862  | 4.7%       | 0.046 → 0.058 (false alarms 169 → 155) | less fraud than V1 expected (0.79×) |
| PH payment on delivery | 15,024 | 11.0%      | 0.127 → **0.052**                      | more fraud than V1 expected (1.11×) |

- **Thailand: the biggest improvement.** Recall more than tripled (0.13 → 0.41), and the most under-scored
  combination, generic creditcard, went from 7% to 56% of fraud caught.
- **Malaysia: better but still weak.** Recall tripled (0.02 → 0.08), but 92% of Malaysian fraud is still missed.
- **Philippines: worse.** Recall fell (0.12 → 0.07; 175 more missed) while false alarms fell by 1,033.
  PH payment on delivery moved the wrong way. A likely reason, not yet tested: V1 used one order-value
  slope for all countries, while V2 learned PH's own flatter one (PH fraud only rises from 5.8% to 11.0%
  across value deciles), which pulls many PH orders below the threshold.
- **The core pattern remains:** PK/BD orders are still 91% of all flags (90.8% → 91.4%).

## 5. Trade-offs and verdict

- **V2 is better than V1** under my pass rule and the team rule (highest precision with recall ≥ 0.60):
  it clears the floor V1 missed, catches 120 more fraud orders and raises 1,084 fewer false alarms.
  V2 replaces V1 as my candidate for the PBI-26 V2 review.
- **It only partly fixes the weakness.** The combined clues helped exactly where V1 was most mis-scored
  (Thailand), but PH got worse and V2 still reaches recall 0.60 mainly by flagging PK/BD: they hold about
  60% of all fraud, and one shared threshold must reach 0.60 overall.
- **The limit is the five inputs, not the settings.** C hardly mattered, and Elan's V2 (#369) reached the
  same conclusion with gradient boosting. The next real step is a new timing-safe input (needs PBI-06
  approval), not another threshold change.
- **Cost:** 25.8 s instead of 20.3 s per retrain on the base data, which counts toward the 180 s ETL budget.

## 6. Run record

| When (26 Nov) | What happened                                                                                                                                                                                                              |
| ------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 14:13         | `choose-c` picks C = 0.1 on the training folds; selection not opened                                                                                                                                                       |
| 14:41         | Run 1 trained with C = 1.0 by mistake (the edit to 0.1 had not reached the file); the built-in check warned. Precision 0.2793, recall 0.6067                                                                               |
| ~14:50        | Run 2 with C = 0.1: the results in section 3. Its saved file referred to `__main__.CountryCrosses` and could not be loaded by other programs; fixed (the module reruns `main()` under its real name) and covered by a test |
| ~15:28        | Run 3: identical metrics to run 2. Logged as `6f8e9e82…`, then found to save the plain pipeline, whose `predict()` uses 0.5 (Elan's review of #364)                                                                        |
| ~16:30        | V1 and V2 now save a `ThresholdedModel`. Run 4: identical metrics again. Logged as the official V2                                                                                                                         |

**Official V2:** MLflow run `193227496d6b48829b2b4d1c66a2033c` in `spbuy-veron-models`, model
`models:/m-2ab2fcde6fcc4ee988f4772708ef6151`, artifact SHA-256 `9e57650a6f24…`. Read check: 8/8 OK,
including "model's predict() applies the logged decision threshold (0.5949)". The re-logged V1 is run
`5f6b1a962147409087f7752e4a80bc8a` (same metrics as the original V1).

**Selection-split uses** (PBI-18 review trigger at the 5th use), counted as agreed on #366:
(1) V1 scoring, (2) the PBI-24 diagnosis, (3) V2 run 1 (C = 1.0), (4) V2 run 2 (C = 0.1): **4**.
Runs 3 and 4 and the re-saved V1 reproduce identical metrics and are not new uses. The section 4
comparison only re-scores the two finished models; nothing was chosen from it.

## 7. Reproduce (repo root)

```powershell
python -m src.ml.models.veron_v2 choose-c --data-dir data/raw --reference-dir data/processed/evaluation_proposal_v2
python -m src.ml.models.veron_v2 train --data-dir data/raw --reference-dir data/processed/evaluation_proposal_v2 --artifact-dir artifacts/veron_v2/run4
python -m src.ml.models.veron_compare --data-dir data/raw --reference-dir data/processed/evaluation_proposal_v2 --v1 artifacts/veron_v1/run2 --v2 artifacts/veron_v2/run4
python -m src.ml.models.veron_mlflow read --run-id 193227496d6b48829b2b4d1c66a2033c
```

The final-test split was never opened.

## 8. ETL integration (to do with the PBI-33b owner)

Add a mandatory task to `config/model_tasks.yaml`: `id: veron-v2`, `model_version: veron-v2-logreg-crosses`,
`stage: v2`, `entrypoint: src.ml.models.veron_v2:train`. `tests/test_model_runner.py` currently expects
exactly 4 tasks, so the test needs updating in the same change. The `veron-v1` entry's provisional
`model_version` can become `veron-v1-logreg`.

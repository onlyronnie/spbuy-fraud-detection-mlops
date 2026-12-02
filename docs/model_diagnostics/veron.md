# PBI-24 — Veron's V1 diagnosis

Owner: **Veron** · Issue: [#30](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/30) · Tasks: #174, #175
Model diagnosed: `veron-v1-logreg` (logistic regression), PR #364, MLflow run `dd2f827e54ea4a5aa0744e007ac7efb3`

**Data used:** the 5 customer-grouped training folds (`base_train_v1`) and the selection split
(`base_selection_val_v1`). The final test was **not opened** (`final_test_read: false` in `overall.json`).

**Reproduce:**

```powershell
python -m src.ml.models.veron_v1_diagnostics --data-dir data/raw --reference-dir data/processed/evaluation_review_veron --artifact-dir artifacts/veron_v1/run1
```

Tables and charts are written to `artifacts/veron_v1/run1/diagnostics/` (Git-ignored); the three charts used
below are copied into `docs/model_diagnostics/images/`.

## 1. V1 result on the selection split

| Precision | Recall    | F1    | TN      | FP     | FN    | TP    | Orders flagged |
| --------- | --------- | ----- | ------- | ------ | ----- | ----- | -------------- |
| 0.268     | **0.598** | 0.371 | 100,471 | 25,766 | 6,345 | 9,452 | 24.8%          |

Recall is **0.0017 below the 0.60 floor**, so V1 is not champion-eligible under PBI-18.

## 2. Findings

### 2.1 V1 flags orders mainly by country (main finding)

![Share of fraud V1 catches, by country and order value](images/veron_v1_recall_by_country_and_value.png)

| Country | Orders | Real fraud rate | Orders V1 flags | Fraud caught (recall) | Missed frauds |
| ------- | ------ | --------------- | --------------- | --------------------- | ------------- |
| BD      | 9,101  | 30.1%           | **95%**         | 0.98                  | 55            |
| PK      | 27,670 | 24.4%           | **84%**         | 0.92                  | 525           |
| PH      | 41,850 | 8.5%            | 7%              | **0.12**              | 3,153         |
| TH      | 9,621  | 6.3%            | 2%              | **0.13**              | 529           |
| MY      | 53,792 | 4.0%            | 0.3%            | **0.02**              | 2,083         |

- **91% of V1's flags are PK/BD orders** (31,973 of 35,218), although PK/BD are only 26% of orders.
- PK and BD hold **60% of all fraud** (9,481 of 15,797), so flagging almost every PK/BD order alone reaches
  recall ≈ 0.60. **91% of the fraud V1 misses is in PH, MY and TH** (5,765 of 6,345).
- Same real risk, different treatment: **PK, cheapest orders (SGD 0–1.78): 17% fraud, 74% caught.
  TH, most expensive orders (SGD 13.33–203): 22% fraud, only 25% caught.**

### 2.2 V1 gets single clues right but combinations wrong

![Real vs expected fraud by payment method and country](images/veron_v1_observed_vs_expected.png)

Expected fraud = V1's scores converted back to real-world probabilities (undoing `class_weight="balanced"`).

- Overall, and for **each country on its own** (0.99–1.11×) and most **payment methods on their own**
  (about 0.96–1.06×; cybersource 1.19×), V1 expects about the right amount of fraud.
- **Combinations** are off, in opposite directions:

| Payment method      | More fraud than V1 expected              | Less fraud than V1 expected                    |
| ------------------- | ---------------------------------------- | ---------------------------------------------- |
| credit card         | **MY: 200 real vs 134 expected (1.50×)** | **PH: 415 real vs 524 expected (0.79×)**       |
| payment on delivery | PH: 1,651 vs 1,491 (1.11×)               | MY: 423 vs 485 (0.87×); TH: 232 vs 265 (0.88×) |
| generic creditcard  | **TH: 91 vs 35 (2.58×)**                 | —                                              |

### 2.3 The threshold has no safety margin

![Recall at V1's threshold across customer groups](images/veron_v1_fold_recall.png)

The threshold (score ≥ 0.592) was chosen so the 5 training folds **together** reach recall 0.600. Individually
they reached 0.609, 0.592, 0.595, 0.608 and 0.597; the selection split reached 0.598.
**4 of 6 held-out customer groups fell just below 0.60.**

### 2.4 Note: order value on its own is misleading

Across all orders, V1 catches 76% of fraud in the cheapest group but 43–48% in mid-priced groups. This is a
**country effect**: cheap orders are mostly PK/BD orders. Inside every country, fraud **rises** with order value
(cheapest → most expensive group: TH 2.6% → 22.0%, MY 1.6% → 8.4%, PH 5.8% → 11.0%, PK 17.1% → 55.9%,
BD 26.1% → 45.9%), at a different rate per country.

## 3. Weakness

V1's weakness is that it looks at each clue separately and adds them up. It can't learn that a clue means different things in different countries (credit card in MY doesn't equal credit card in PH). The evidence: V1 expects about the right amount of fraud for each country and each payment method on its own, but credit card fraud in MY was 200 real vs 134 expected, while in PH it was 415 real vs 524 expected. Because of this, V1 ends up flagging mainly by country: 91% of its flags are PK/BD orders, and 91% of the fraud it misses is in PH, MY and TH.

## 4. Proposed V2 improvement

For V2 I will keep logistic regression and the same five PBI-06 inputs, but add combined clues so that a clue can mean something different in each country. I will add every country × payment method combination and every country × order-value group combination, not only the ones highlighted in this diagnosis, so the model can also learn combinations I did not spot. The order-value groups will be set from the training data only, inside the pipeline, so nothing is learned from the selection split. Country × payment method targets the errors in 2.2 (credit card under-expected in MY, over-expected in PH), and country × order value targets 2.1, where expensive orders in PH, TH and MY are risky but rarely flagged.

To stop rare combinations from fitting noise, I will choose the regularisation strength (C) on the 5 training folds. I will also choose the threshold so that the lowest training fold still reaches recall 0.60, which gives the safety margin V1 lacked (2.3). This threshold change supports the main change but does not count as V2 by itself. Everything else stays the same (the PBI-18 split, rules and selection reference), so V1 and V2 are compared fairly.

V2 counts as better if its selection recall is at least 0.60 and its precision is above V1's 0.268. I will rerun these diagnostics on V2 to check that more fraud is caught in PH, MY and TH and that the combinations in 2.2 move closer to 1.0×. Limit: V2 still only sees the same five inputs, so fraud those inputs cannot describe will still be missed, and three-way combinations (e.g. credit card in MY at high prices) are not included.

## 5. Evidence files

In `artifacts/veron_v1/run1/diagnostics/`: `overall.json`, `folds.csv`, `segments_country_code.csv`,
`segments_country_x_value.csv`, `segments_payment_method.csv`, `segments_payment_x_country.csv`,
`false_positives.csv`, `false_negatives.csv`.

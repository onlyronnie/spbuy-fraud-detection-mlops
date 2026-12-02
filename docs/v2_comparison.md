# V2 comparison for team review

[Task #198](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/198) under [PBI-26 #38](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/38).
This compares recorded original base-model runs. It uses no cumulative retrains,
new scoring, fitting or final-test evidence.

- Base dataset SHA-256 `0403e312184d0caa4839e60c9d7481f30700811bc59ac8229d07606f04bad14e`.
- `base_selection_val_v1` membership SHA-256 `4192f291d2d213034078a2bdc21af816647a039bec1fb1d4b1099668ba52c879`.
- Each row reconciles to 142,034 orders, including 15,797 frauds and 126,237 nonfrauds.
- Precision = TP / (TP + FP), recall = TP / (TP + FN), F1 = 2TP / (2TP + FP + FN).
  Eligibility uses the exact test 5 × TP ≥ 3 × (TP + FN); eligible rows
  are ranked by exact precision. Ties go to higher recall, then fewer false
  alarms, then stable candidate ID. No eligible pair ties in these results.
  Reviews = TP + FP. The displayed metrics are rounded.
- All four original V2 run IDs were read back as FINISHED with the same base
  dataset and named selection reference. The membership hash is explicit on the
  Veron, Titus and Shajesh run tags. Elan's original run has the dataset and
  reference tags; its run metadata does not independently attest the membership
  hash. The [model evidence](evidence/elan_v2.json) and
  [reviewed comparison](https://github.com/onlyronnie/ST1519-CA1-SPBuy/pull/369) describe the same PBI-18 reference.

| Rank | Candidate | Precision | Recall | F1 | TP | FP | FN | TN | Eligible | Reviews |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- | ---: |
| 1 | Elan V2 · `elan-hgb-v2` | 0.291003 | 0.605621 | 0.393113 | 9567 | 23309 | 6230 | 102928 | Yes | 32876 |
| 2 | Elan V1 · `elan-hgb-v1` | 0.290778 | 0.607014 | 0.393201 | 9589 | 23388 | 6208 | 102849 | Yes | 32977 |
| 3 | Titus V2 · `titus-mlp-ensemble-v2` | 0.289717 | 0.605495 | 0.391912 | 9565 | 23450 | 6232 | 102787 | Yes | 33015 |
| 4 | Veron V2 · `veron-v2-logreg-crosses` | 0.279442 | 0.605938 | 0.382490 | 9572 | 24682 | 6225 | 101555 | Yes | 34254 |
| 5 | Shajesh V1 · `shajesh-tree-v1` | 0.277205 | 0.628410 | 0.384708 | 9927 | 25884 | 5870 | 100353 | Yes | 35811 |
| — | Shajesh V2 · `shajesh-forest-v2` | 0.277975 | 0.594733 | 0.378869 | 9395 | 24403 | 6402 | 101834 | No | 33798 |

## Original runs and thresholds

| Candidate | Fitted threshold | Original run | Logged model or registered reference | Owner evidence |
| --- | ---: | --- | --- | --- |
| Elan V1 | 0.5743802276295468 | `49774918321f4ccaac14f2dd34d555bd` | `models:/spbuy-fraud-elan-hgb/1` | [#359](https://github.com/onlyronnie/ST1519-CA1-SPBuy/pull/359) |
| Shajesh V1 | 0.6236695006325459 | `98b706d480184199825fe1392e6c6dc4` | `models:/spbuy-fraud-shajesh-tree/1` | [#365](https://github.com/onlyronnie/ST1519-CA1-SPBuy/pull/365) |
| Elan V2 | 0.576293147187816 | `dbde01e5547749c3bcecf7d29432b3b4` | `models:/m-93f1a4fae5474148b684442c6b0fee58` | [#369](https://github.com/onlyronnie/ST1519-CA1-SPBuy/pull/369) |
| Veron V2 | 0.5948738637882164 | `193227496d6b48829b2b4d1c66a2033c` | `models:/m-2ab2fcde6fcc4ee988f4772708ef6151` | [#372](https://github.com/onlyronnie/ST1519-CA1-SPBuy/pull/372) |
| Titus V2 | 0.14131890771843422 | `ac0fd3ca2e4a4bcb8c89a76dfe066e89` | `models:/m-a8ce9b7fe809420a99282e2fde657804` | [#375](https://github.com/onlyronnie/ST1519-CA1-SPBuy/pull/375) |
| Shajesh V2 | 0.6305520700533178 | `267d69beb94e40ce81feb51ccf66ebb2` | `models:/m-945ebd65a7334cc7938437a3219a7c03` | [#380](https://github.com/onlyronnie/ST1519-CA1-SPBuy/pull/380) |

The fitted source revisions reported by MLflow are `26f45c4d1e5474fbccf0c6672ad4791261d5bcc3`
for Elan V2 and `ad12c9105bd876017942c2460785dcb3777d92f2` for Shajesh V2.
The original Titus V2 run has a [training-code digest](evidence/titus_v2_mlflow.json);
an exact fitted Git commit was not established. Veron's exact decision threshold
and fitted SHA-256 `9e57650a6f2443959e58927bbcfd7cdb94fb5f8b1c9251e28dc641a8b31f82b7`
came from original-run metadata. Its exact fitted Git commit was not established.
The V1 finalist mappings come from [PBI-22](model_registry.md). Other V1 candidates
remain in [V1 comparison history](v1_comparison.md); all missed the recall floor.
Shajesh's earlier logistic regression [#358](https://github.com/onlyronnie/ST1519-CA1-SPBuy/pull/358)
was evaluated before the official Decision Tree was chosen. Both results
remain in the record. The [team decision](model_reviews.md) supersedes the
conditional wording in the historical V1 comparison.

| Candidate | Original logged model | Fitted artifact SHA-256 |
| --- | --- | --- |
| Elan V1 | `models:/m-c5b2efd31bf9463ea503842c92752abb` | `4363885aeb361bd2139c1f722dfa511f773877584a237268d14701d465a9d74d` |
| Shajesh V1 | `models:/m-cfb311cebeb946cf967c13ac8d512e80` | `24467567fc407ddb3c3b5953f20bd6e3eb944027526f0b6c8121d749503b8982` |
| Elan V2 | `models:/m-93f1a4fae5474148b684442c6b0fee58` | `a3f3e3e82cfade604c6d996aad4893809fbe47d80d1d128892fc0a2410f0f61a` |
| Veron V2 | `models:/m-2ab2fcde6fcc4ee988f4772708ef6151` | `9e57650a6f2443959e58927bbcfd7cdb94fb5f8b1c9251e28dc641a8b31f82b7` |
| Titus V2 | `models:/m-a8ce9b7fe809420a99282e2fde657804` | `126a6f959e7238c0e0d9e8323b6ea090354d730d9a3fce9e5111f7f77a53d6ee` |
| Shajesh V2 | `models:/m-945ebd65a7334cc7938437a3219a7c03` | `7fbadcdf6d45987c7c5b7d940d8d337017294b3caf1bd23e01e543d7b62c5c7e` |

Hashes are from the owner and [registration receipts](evidence/pbi22_registration.json).

## Standings at each original V2 publication

The rows below use original publication timestamps in ascending order. Each
snapshot adds the triggering V2 to all previously eligible candidates. They
are evidence for review, with no implied approval, historical meeting or
change to registry state. The candidate figures and run IDs are above.

| Trigger in publication order | Precision ranking of eligible candidates | Trigger result |
| --- | --- | --- |
| Elan V2 | Elan V2 → Elan V1 → Shajesh V1 | Clears recall floor |
| Veron V2 | Elan V2 → Elan V1 → Veron V2 → Shajesh V1 | Clears recall floor |
| Titus V2 | Elan V2 → Elan V1 → Titus V2 → Veron V2 → Shajesh V1 | Clears recall floor |
| Shajesh V2 | Elan V2 → Elan V1 → Titus V2 → Veron V2 → Shajesh V1 | Below recall floor |

Elan V2 has the highest eligible precision. Compared with the current Elan V1
champion, it misses 22 more frauds, produces 79 fewer false alarms and reduces
review demand by 101. Both Elan versions lead the measured precision ranking.
The Shajesh forest misses 532 more frauds than the Decision Tree, produces
1,481 fewer false alarms and reduces review demand by 2,013. Its recall of
0.594733 makes it ineligible. Analyst capacity is unmeasured.

## Team decisions pending

The initial V1 champion was approved in [#29](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/29) and
promoted in [#376](https://github.com/onlyronnie/ST1519-CA1-SPBuy/pull/376) as `models:/spbuy-fraud-elan-hgb@champion`
at version 1. [Independent retrieval](https://github.com/onlyronnie/ST1519-CA1-SPBuy/pull/376#issuecomment-7257564190)
verified that pointer. The V2 discussion must record the review date, participants,
trade-off decision, and any agreed registry action for each trigger. [#199](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/199)
tracks registry and champion proof, [#200](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/200) tracks the actual
review record, and [#201](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/201) requires the team's final lock
before a single sealed final-test release. This preparation does not add a
selection round or change the champion.

**Decision for the team:** After reviewing the four triggers and checking the
protocol refresh triggers, do we adopt the measured top two (Elan V2 and
Elan V1) and promote Elan V2, or retain Elan V1 as champion and record the
reason for retaining it despite Elan V2's higher precision?

For the measured top-two proposal, the registry owner can reconcile the
original logged Elan V2 model `models:/m-93f1a4fae5474148b684442c6b0fee58`
and run `dbde01e5547749c3bcecf7d29432b3b4` under the existing
`spbuy-fraud-elan-hgb` name. Verify the assigned version before recording the
full registered-model URI. Elan V1 already resolves by exact reference
`models:/spbuy-fraud-elan-hgb/1`. If the team retains V1 as champion, its
alias stays on version 1. Record the actual decision and verified registry
links in #200 before considering the final lock.

# PBI-48 post-ETL review

[Review trigger #316](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/316) ·
[Comparison and registry #317](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/317) ·
[Approval and rollback #318](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/318)

## Selection round 3

The trigger is the successful 29 November isolated `practice_perf` rehearsal,
execution `20261129T141220Z-5b085e5b` at `371851a`. It inserted 20,000 orders and
20,000 labels, committed the batch and recorded post-load state `done` after
eight successful mandatory fits and eight verified MLflow publications. The
cumulative dataset was `base+practice_perf_n969872_447e327604d7`.
The [ETL receipt](evidence/fresh_three_worker_rehearsal.json) records the run and
logged-model links, metrics, exact fitted-file hashes and reload checks.
[Independent post-restart verification](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/242#issuecomment-7259295800)
also verified the rehearsal artifacts and their threshold decisions on synthetic
probes. Earlier recoveries on this practice batch remain execution evidence.

The frozen reference is `base_selection_val_v1`, SHA-256
`4192f291d2d213034078a2bdc21af816647a039bec1fb1d4b1099668ba52c879`.
Two selection rounds preceded this review ([V1](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/171)
and [V2](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/200)).
The [round decision](model_reviews.md#post-etl-selection-round-3) records
this as use 3 of 5 and retains both registered finalists.

## Saved selection results

All eight rows reconcile to 142,034 selection orders, with 15,797 frauds and
126,237 nonfrauds. The table uses recorded confusion counts at each saved
fitted threshold. Ranks use exact precision among candidates with exact recall
of at least 0.60 under [PBI-18](model_evaluation.md). Review volume is TP + FP.

| Rehearsal rank | Task | Precision | Recall | TP | FP | FN | TN | Reviews | MLflow run ID | Logged model URI |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- | --- |
| 1 | `titus-v2` | 0.288076 | 0.612331 | 9,673 | 23,905 | 6,124 | 102,332 | 33,578 | `24732e704d974b268d5d49c56d69aa7f` | `models:/m-ca8e555d669e4170bcd321810aa402c6` |
| 2 | `elan-v2` | 0.287179 | 0.613408 | 9,690 | 24,052 | 6,107 | 102,185 | 33,742 | `0805debeeedd464d8d086b06c9591b5b` | `models:/m-c683abb27a21499c95c1810a45bb9bee` |
| 3 | `elan-v1` | 0.285513 | 0.615180 | 9,718 | 24,319 | 6,079 | 101,918 | 34,037 | `9e4a17df227b4bcf8a7c73b7ed12bc37` | `models:/m-2336a54d28a846ef9af8e69f7830021d` |
| 4 | `veron-v2` | 0.277095 | 0.609356 | 9,626 | 25,113 | 6,171 | 101,124 | 34,739 | `770931b7f2a64cb69d2103ec799f2cc8` | `models:/m-42118d801e0b4da39b6e49511ef9ada7` |
| 5 | `shajesh-v2` | 0.271750 | 0.608217 | 9,608 | 25,748 | 6,189 | 100,489 | 35,356 | `9dd441fbdf0b4063be17149c4f181f1b` | `models:/m-1e614ba542db477ab57af8b9fa0a068d` |
| 6 | `titus-v1` | 0.270094 | 0.646262 | 10,209 | 27,589 | 5,588 | 98,648 | 37,798 | `208671fcc9f8468f9b11b4d2bcbbcafa` | `models:/m-782ce9d448f34fd7b76d9a1afb3ffa53` |
| Ineligible | `shajesh-v1` | 0.299983 | 0.564854 | 8,923 | 20,822 | 6,874 | 105,415 | 29,745 | `b057702d64904606829c46ecb7787285` | `models:/m-02561420932b4c5493a292a83ede3e23` |
| Ineligible | `veron-v1` | 0.268564 | 0.599861 | 9,476 | 25,808 | 6,321 | 100,429 | 35,284 | `7359d65b7c894f7c81fb5cc63c8033ef` | `models:/m-8ebc94d9f77b480e895c787a70d7e883` |

Titus V2 and Elan V2 lead **among the practice retrains**. Titus V2 produces
164 fewer reviews and 147 fewer false alarms than the Elan V2 retrain, with
17 more missed frauds. Both trail the registered original finalists on
precision under the same recall floor. The original Elan V2 has precision
0.291003 and recall 0.605621, and the original Elan V1 has precision 0.290778
and recall 0.607014. Both use the same frozen reference, with the original
Elan V2 membership provenance supplied by the reviewed evidence.
[Original comparison](v2_comparison.md) ·
[Original V2 registry receipt](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/199#issuecomment-7258501451)

## Promotion assessment

- **Selection reuse.** This was use 3 of 5. The rehearsal
  receipt itself recorded `promotion_allowed: false` and
  `SELECTION_HISTORY_UNVERIFIED`. It recorded no selection round or increment.
- **Fraud-rate change.** The practice batch contains 2,348 fraud labels in 20,000
  orders (11.74%). The cumulative population is 106,770 in 969,872 (11.01%), and
  the frozen selection population is 15,797 in 142,034 (11.12%). These differences
  are below the five-percentage-point review threshold.
- **Unseen categories and input contract.** The
  [offline check on #79](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/79#issuecomment-7261084494)
  matched all three source CSV hashes and found 0 of 20,000 unseen values
  for each of `payment_method`, `collect_type` and `country_code` against
  the base training vocabulary. The replay's overall join fingerprint
  differed from the rehearsal receipt. The checked schema and feature
  contract, binary `is_fraud=1` target, and prediction point after order
  placement and before fulfilment remain the same.
- **Decision.** Retain the registered original finalists and current
  champion. The trigger is a synthetic practice batch in an isolated schema,
  and no eligible practice retrain outranks either original finalist. No
  additional registry aliases or versions were created in this review.

| Registry pointer | Reference |
| --- | --- |
| Current champion | `models:/spbuy-fraud-elan-hgb@champion` → `models:/spbuy-fraud-elan-hgb/2`, run `dbde01e5547749c3bcecf7d29432b3b4` |
| Second finalist and rollback | `models:/spbuy-fraud-elan-hgb/1`, run `49774918321f4ccaac14f2dd34d555bd` |

Any later change requires a recorded team decision and a verification by
exact version before moving the alias. After a move, independently resolve
and load the alias, verify the original run and expected probe predictions,
and record the previous and new pointers. If verification fails, restore
and verify the previous version using the
[team's promotion and rollback procedure](champion_promotion.md). Keep these
steps outside timed ETL. The sealed final test stays under
[#201](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/201).

Titus's [V3 proposal](https://github.com/onlyronnie/ST1519-CA1-SPBuy/pull/389)
reported training-only results. It is not part of this selection comparison.

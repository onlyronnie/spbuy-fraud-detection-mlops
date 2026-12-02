# V1 model review evidence

Task [#170](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/170) under
[PBI-21 #27](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/27).
Prepared for [#171](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/171).
The team's decision is recorded below and on #171.

## Verified validation results

See the [generated comparison](v1_comparison.md) for all five recorded rows,
confusion counts, review demand, exact thresholds, run IDs, source commits
and evidence links. All rows match the approved selection population of
142,034 orders, including 15,797 frauds and 126,237 nonfrauds. The command
checks the dataset, protocol and reference identities and reconciles precision,
recall and F1 with the counts. Eligibility and ordering use exact count ratios
and the configured recall floor of 0.60. Display rounding has no effect.

Elan and the proposed Shajesh Decision Tree clear the floor. Veron, Titus and
Shajesh's earlier logistic regression fall below it. If the team chooses
#365 as Shajesh's official V1, Elan ranks first and the tree second by
eligible precision. If the team uses #358, Elan is the sole eligible model.
The team chose #365 as Shajesh's official V1 (#171), so Elan ranks first and the tree second.

The current Veron artifact is the threshold-preserving replacement
`5f6b1a962147409087f7752e4a80bc8a`. The owner reported the same counts and
threshold as the initial scoring and Elan verified the replacement with
8/8 checks. Run `dd2f827e54ea4a5aa0744e007ac7efb3` in #361 remains
historical. [Replacement evidence and review](https://github.com/onlyronnie/ST1519-CA1-SPBuy/pull/364#issuecomment-7186462100)

Published receipts and reviews identify all five runs. The exact run Git tags
for Elan and Veron could not be rechecked. Titus's published code digest
matches both inspected #373 source commits and does not distinguish between
them. Read-only MLflow requests for the five run IDs timed out. The pinned
evidence commits and the known fitted-run commits are shown separately.
Veron's and Titus's approved partition identities are corroborated by their
hash-checking loaders, the reviewed reference runs and the approved #350
config. The comparison performed no live model loads.

## Workload discussion

Review demand is TP + FP at the recorded threshold, on the common selection
set. These counts describe demand across this reference. **Analyst capacity
is unmeasured.** Obtain actual orders per review window, staffing and handling
time before making a capacity commitment.

- Compared with Elan, the proposed tree catches **338 more frauds** and
  generates **2,496 more false alarms**, for **2,834 additional reviews**.
- Titus flags **1,104 fewer orders** than Elan and generates **896 fewer
  false alarms**, while missing **208 more frauds**. Its higher precision
  cannot qualify it at the agreed recall floor.
- Elan catches **137 more frauds** than Veron with **2,378 fewer false
  alarms**. Compared with the earlier Shajesh model, Elan catches **134 more
  frauds** with **2,202 fewer false alarms**.

## Selection history and protocol review triggers

The selection reference has been used in three champion-selection rounds.
The [round 3 entry](#post-etl-selection-round-3) records the practice-batch
comparison and the decision to retain the registered finalists.

The approved reference is `base_selection_val_v1`. The protocol counts
champion-selection comparison rounds. Individual candidate evaluations,
same-result reproductions and automated retraining or logging are tracked
separately. Do not add individual activity counts to infer a team round count.

- Shajesh recorded two manual V1 candidate evaluations. The #358 logistic
  regression was scored first. Its result was known before the algorithm
  changed to the #365 Decision Tree. Both evaluations remain visible.
  [Candidate history](https://github.com/onlyronnie/ST1519-CA1-SPBuy/blob/bc708b7665ace2592cb55c755f3563cd0cf541ed/docs/evidence/shajesh_selection_history.json)
- Elan reports one V1 selection use for the published model. His V2 PR
  records one V2 scoring and same-result reproductions.
  [Elan V1](https://github.com/onlyronnie/ST1519-CA1-SPBuy/pull/359) · [Elan V2](https://github.com/onlyronnie/ST1519-CA1-SPBuy/pull/369)
- Titus scored each model once as an individual design check on 26 Nov 2026 on
  `base_selection_val_v1`. V1 `titus-mlp-v1` (run `b8692357c4324d5282c8026170174836`,
  recall 0.5938) missed the floor. V2 `titus-mlp-ensemble-v2` (run
  `ac0fd3ca2e4a4bcb8c89a76dfe066e89`, recall 0.6055) cleared it. Same-result
  reproductions are tracked separately. The evaluations contribute zero team rounds.
  [Titus confirmation on #171](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/171#issuecomment-7256849501).
  [Original V1 evidence](titus_v1.md). [Original V2 evidence](titus_v2.md).
- Veron reported four selection activities through his V2 work: V1 scoring,
  V1 diagnosis and two V2 settings evaluated on selection. He treats the
  equivalent relogged V1 and repeat runs as reproductions. The review flags
  his next use for discussion under the fifth-use trigger.
  [Veron history and review](https://github.com/onlyronnie/ST1519-CA1-SPBuy/pull/372)
- **Use 1 of 5:** 29 November V1 top-two review, recorded on
  [#171](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/171).
- **Use 2 of 5:** V2 comparison and registry decision, recorded on
  [#200](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/200).
- **Use 3 of 5:** [Post-ETL selection round](#post-etl-selection-round-3),
  recorded on [#79](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/79).

Review is triggered by the fifth use of a reference, an absolute fraud-rate
change above five percentage points, unseen categorical values above 5% of a
new batch, or changes to schema, target or prediction point. A trigger or
unknown round history pauses promotion. If a refresh is approved, document
the distinct labelled validation version, exclude its IDs and customer
groups from fitting for that round, and retain the old results. The sealed
final test is reserved for the later protocol release.
[Approved protocol](model_evaluation.md#repeated-selection-and-refresh-triggers) · [Protocol review #350](https://github.com/onlyronnie/ST1519-CA1-SPBuy/pull/350)

## Post-ETL selection round 3

On 30 November 2026 (SGT), PBI-48 owner Elan recorded the comparison of the
eight fits from the isolated `practice_perf` execution
`20261129T141220Z-5b085e5b` as use **3 of 5** on
`base_selection_val_v1` (two prior uses). The
[comparison and trigger checks](post_etl_model_review.md) record the reference
hash, run IDs and verification evidence. [Elan’s review](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/79#issuecomment-7261084494) ·
[Veron’s agreement](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/79#issuecomment-7261217297).
Titus and Shajesh had no recorded position on #79 at closeout.

The previous and resulting champion pointer is
`models:/spbuy-fraud-elan-hgb@champion` → version 2, original run
`dbde01e5547749c3bcecf7d29432b3b4` (precision 0.291003, recall 0.605621).
Version 1, original run `49774918321f4ccaac14f2dd34d555bd`
(precision 0.290778, recall 0.607014), remains second finalist and rollback.
Both originals outranked the eligible practice retrains by precision. The
[independent registry receipt](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/199#issuecomment-7259295540)
verified both versions and the alias. Any later rollback follows the
[verified rollback procedure](champion_promotion.md). The decision was
recorded outside timed ETL. No registry write or sealed final-test access
was required.

## Graded discussion record

| Field | Actual record |
| --- | --- |
| Meeting date and participants | No graded Scrum meeting record is available. The decision was made in the team chat on 28–29 Nov 2026 (Veron, Elan, Titus, Shajesh) and recorded on [#171](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/171). PBI-21's graded-discussion criterion therefore stays open, and so does #171. |
| Official Shajesh V1 identity | `shajesh-tree-v1` (#365, run `98b706d480184199825fe1392e6c6dc4`). The #358 logistic regression was scored first, and its result was known before the switch. Both evaluations stay recorded. Elan preferred the LR as V1 and raised this concern; the team chose the tree. |
| Analyst capacity and workload decision | Capacity is still unmeasured. Accepted for the shortlist: the tree needs 2,834 more reviews than `elan-hgb-v1` (338 more frauds caught, 2,496 more false alarms). Measure capacity before any capacity commitment. |
| Prior team rounds and review or refresh decision | 1 completed team champion-selection round on `base_selection_val_v1` (use 1 of 5): this 29 Nov V1 top-two review, with 0 prior uses. Individual V1/V2 evaluations, same-result reproductions, ETL retraining and logging, and the PBI-14 infrastructure test are tracked separately ([model_evaluation.md](model_evaluation.md#repeated-selection-and-refresh-triggers)). Trigger check: not the fifth use; no new batch in `spbuy` since the base load; no schema, target or prediction-point change. No refresh needed. The PBI-26 V2 review is documented separately below (use 2). |
| Recall-floor exception, if any | None. Both selected models reach recall 0.60. |
| V1 top two and rationale | 1. `elan-hgb-v1` (precision 0.2908, recall 0.6070). 2. `shajesh-tree-v1` (precision 0.2772, recall 0.6284). PBI-18 rule: recall at least 0.60 on `base_selection_val_v1`, then ranked by precision. Veron (0.5983), Titus (0.5938) and Shajesh's LR (0.5985) are below the floor. V2 models are compared later under PBI-26 (#38). |
| Approval, signatures and evidence links | Top-two decision (proposed by Veron on #171): "Agree" on #171 by Elan and Titus, 29 Nov. Shajesh: his own V1 designation on #171 (28 Nov) and "yea for now yes" in the team chat (29 Nov, screenshot on #171), given while he could not access GitHub. Veron's round-count proposal was confirmed on #171 by [Elan](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/171#issuecomment-7256298003) and [Shajesh](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/171#issuecomment-7256366954) on 29 Nov and [Titus](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/171#issuecomment-7256849501) on 29 Nov. Ranking in [v1_comparison.md](v1_comparison.md) (#379); registration in PBI-22 (#172, [model_registry.md](model_registry.md)). |
| Champion decision | Confirmed on [#29](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/29#issuecomment-7257102933). The rank-1 candidate was promoted and verified. See the [current champion and evidence](model_registry.md#current-champion). |

## Reproduction

From the repository root:

```powershell
python -m scripts.compare_v1_evidence --output docs/v1_comparison.md
python -m unittest tests.test_compare_v1_evidence tests.test_evaluation_splits -v
git diff --check
```

The generator reads [normalized aggregate records](evidence/v1_comparison.json),
the [approved config](../config/model_evaluation.json) and the
[reference manifest](evaluation_reference_manifest.json). Missing or
incompatible evidence is labelled and prevents a four-student ranking.

The reproduction and all 13 comparison and split tests passed on Windows with
Python 3.13.3. The targeted run evaluates aggregate evidence and synthetic split
fixtures. Broader discovery was stopped to keep verification scoped.

## V2 review decision (round 2)

The 29 Nov 2026 discussion on #200 recorded agreement from Elan, Shajesh,
Titus and Veron to adopt `elan-hgb-v2` and `elan-hgb-v1` as the top two and
promote V2. The [comparison](v2_comparison.md) records each original V2
publication. At the agreed threshold V2 has 0.291003 precision and 0.605621
recall, compared with V1 at 0.290778 and 0.607014. It reduces the review queue
by 101 orders at the cost of 22 additional missed frauds.

The review is use 2 of 5 on `base_selection_val_v1`. Shajesh verified that
the source schema still contained only the original base batch with the same
labelled-order fingerprint. The discussion identified no refresh trigger.
The original Elan V2 MLflow run has no selection-membership SHA-256 tag.
The [reviewed evaluation](v2_comparison.md#v2-comparison-for-team-review)
and its [Elan V2 evaluation evidence](evidence/elan_v2.json) supply the
`base_selection_val_v1` membership provenance.

[Team decision](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/200#issuecomment-7258381385) ·
[Operator receipt](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/199#issuecomment-7258501451) ·
[Current champion and rollback pointer](model_registry.md#current-champion).
[Independent registry retrieval](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/199#issuecomment-7259295540)
verified both finalists and the champion alias after the restart. This entry
records the consolidated team review. The per-publication comparison tables
record standings from the saved results. Separate per-trigger team decisions
and registry actions are not evidenced in the available history.
The final selection lock under #201 is pending. This round used the selection set only.

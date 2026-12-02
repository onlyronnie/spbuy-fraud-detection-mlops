# PBI-22: registered top-two V1 candidates

Owner: **Veron** · Issues: #28 (PBI-22), #172 (T01) · Decision: PBI-21 #171, [model_reviews.md](model_reviews.md)
Status: **Naming scheme approved by Titus, 2026-11-29 ([#172](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/172)). Both candidates were registered on 29 Nov 2026 (section 4). PBI-23 promoted the initial champion below.**

## 1. Naming and reference scheme (approved by Titus, 2026-11-29)

PBI-14 left the registry naming for graded models open ([mlflow_access_tests.md](mlflow_access_tests.md) §2).
This is the scheme, recorded here before any graded candidate is registered.

| Rule | Value |
| --- | --- |
| One registered-model name per student and algorithm | `spbuy-fraud-<student>-<algorithm>`, lowercase with hyphens: `spbuy-fraud-elan-hgb`, `spbuy-fraud-shajesh-tree` |
| Different algorithms get different names | Titus's example (#172): his MLP and his five-MLP average would be `spbuy-fraud-titus-mlp` and `spbuy-fraud-titus-mlp-ensemble`, not two versions of one name. |
| No version in the name | The registry numbers the versions. A later model of the same student and algorithm becomes the next version of that name, with its own tags. |
| Always refer by full reference | `models:/<name>/<version>`, e.g. `models:/spbuy-fraud-elan-hgb/1`. Never an alias on its own. |
| Aliases | PBI-22 sets none. PBI-23 sets `@champion` on **one** name only. An alias belongs to one name: `spbuy-fraud-elan-hgb@champion` and `spbuy-fraud-shajesh-tree@champion` would be two different pointers. |
| Tags on every version | `pbi`, `rank`, `candidate`, `student`, `algorithm`, `source_run_id`, `logged_model_id`, `source_pr`, `fitted_artifact_sha256`, `selection_precision`, `selection_recall`, `threshold`, `reference`, `decision`. `fitted_artifact_sha256` is copied from the owner's published evidence (Elan #359, Shajesh `docs/evidence/shajesh_v1.json`); the script does not download or re-hash the fitted file. |
| Test entries stay separate | `infra-test-dummy` (PBI-14) is never a graded candidate. |

## 2. The two candidates

Validation-only results on `base_selection_val_v1` (142,034 orders, 15,797 fraud), from [v1_comparison.md](v1_comparison.md).

| Rank | Candidate | Student | Precision | Recall | F1 | Reviews (TP + FP) | Threshold | Source run | Source PR |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | --- | --- |
| 1 | `elan-hgb-v1` | Elan | 0.290778 | 0.607014 | 0.393201 | 32,977 (23.22%) | 0.574380 | `49774918321f4ccaac14f2dd34d555bd` | #359 |
| 2 | `shajesh-tree-v1` | Shajesh | 0.277205 | 0.628410 | 0.384708 | 35,811 (25.21%) | 0.623670 | `98b706d480184199825fe1392e6c6dc4` | #365 |

## 3. Why these two (PBI-18 protocol)

- **Rule:** a candidate must reach recall 0.60 on the selection reference. Eligible candidates are ranked by precision.
- **Elan's gradient boosting** reaches the floor (0.6070) with the highest eligible precision (0.2908): rank 1.
- **Shajesh's Decision Tree** reaches the floor (0.6284) with precision 0.2772: rank 2. Shajesh designated it as his V1 on 28 November (#171). His logistic regression (#358) was scored first, and its result was known before he switched to the tree. Both evaluations stay in the record. Elan preferred the logistic regression as the official V1 and raised this concern.
- **Not eligible:** Veron (recall 0.5983), Titus (0.5938) and Shajesh's logistic regression (0.5985) are below the floor.
- **Trade-off:** compared with Elan, the tree catches 338 more frauds but raises 2,496 more false alarms, so 2,834 more reviews. Analyst capacity is still unmeasured ([model_reviews.md](model_reviews.md)).
- **PBI-23 owns the champion decision.** The team confirmed one completed selection round in [model_reviews.md](model_reviews.md). The [promotion decision](#pbi-23-promotion-decision) records the team approval.

## 4. Registered versions

Registered on 29 Nov 2026 with `scripts/register_top_two.py`: **RESULT: PASS (20/20 checks)**.
A second run reused version 1 of both names and passed again, so there are no duplicate versions.

| Rank | Full reference | Candidate | Student | Source run | Logged model | Flags on made-up orders |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | `models:/spbuy-fraud-elan-hgb/1` | `elan-hgb-v1` | elan | `49774918321f4ccaac14f2dd34d555bd` | `m-c5b2efd31bf9463ea503842c92752abb` | [0, 0, 1, 1, 1, 1] |
| 2 | `models:/spbuy-fraud-shajesh-tree/1` | `shajesh-tree-v1` | shajesh | `98b706d480184199825fe1392e6c6dc4` | `m-cfb311cebeb946cf967c13ac8d512e80` | [0, 0, 1] |

Both versions were READY with no alias at registration and carry the 14 tags in section 1. `infra-test-dummy` is unchanged.

Evidence: [pbi22_registration.json](evidence/pbi22_registration.json) (every check, no server address) and the screenshots in [evidence/pbi22/](evidence/pbi22/):
`01_register_run.png` (first run), `02_rerun_no_duplicates.png` (second run), `03_models_list.png`, `04_elan_version_1.png`, `05_shajesh_version_1.png` (MLflow UI).

## 5. How to register and check

Needs `mlflow==3.18.0` (the server's version). The server address is in [mlflow_deploy.md](mlflow_deploy.md).

```powershell
# 1. Every check, nothing registered
python -m scripts.register_top_two <tracking-uri> --dry-run

# 2. Register both, load each back by name + version, save evidence
python -m scripts.register_top_two <tracking-uri> --evidence docs/evidence/pbi22_registration.json
```

The script ([scripts/register_top_two.py](../scripts/register_top_two.py)):

1. checks both original runs before changing anything: FINISHED, the right student, the published precision and recall, exactly one logged model, and that it is the **approved** logged model (both IDs are pinned in the script);
2. loads each logged model and checks its `predict()` returns the owner's published 0/1 flags on made-up orders (no real customers, no data split read). The raw values must be exactly 0 or 1 **before** any conversion, so scores such as 0.9 cannot pass, and a table output must have a `flag_for_review` column;
3. registers each logged model under its name and tags the version with its exact source;
4. loads each one back by `models:/<name>/<version>` and repeats the flag check.

It creates no runs and sets no alias. A rerun reuses a version that already points at the same logged model instead of adding a duplicate.

Offline tests (no server needed): `python -m unittest tests.test_register_top_two -v`. They cover fractional values being rejected, valid flags being accepted, the required flag column, and a different logged model on the right run being refused.

The 29 Nov registration (section 4) ran before these checks were tightened after Shajesh's review on #394. A dry run with the tightened script against the same two versions is the follow-up check; no re-registration was needed.

## PBI-23 promotion decision

The team approved `models:/spbuy-fraud-elan-hgb/1` as the initial champion.
It ranks first under PBI-18, with precision 0.290778 and recall 0.607014 on
`base_selection_val_v1`. The team confirmed use 1 of 5 in
[#171](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/171).

[Proposal](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/29#issuecomment-7257102933) ·
[Titus](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/29#issuecomment-7257250315) ·
[Veron](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/29#issuecomment-7257322857) ·
[Shajesh](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/29#issuecomment-7257405554)

### Historical champion in round 1

| Field | Value |
| --- | --- |
| Registered model | `spbuy-fraud-elan-hgb` |
| Version | 1 |
| Alias | `@champion` (on this name only) |
| Run ID | `49774918321f4ccaac14f2dd34d555bd` |
| Load with | `models:/spbuy-fraud-elan-hgb@champion` |
| Same model by version | `models:/spbuy-fraud-elan-hgb/1` |
| Team decision | https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/29#issuecomment-7257102933 |
| Previous champion | none |
| Retired aliases | none |

The [promotion receipt](evidence/champion_promotion.json) records nine
passing checks and a fresh-process readback from shared MLflow. The readback
found this version to be the sole holder of `@champion` and reproduced all six
expected flags, `[0, 0, 1, 1, 1, 1]`. The [dry-run receipt](evidence/pbi23_dry_run.json)
records the preflight. Shajesh independently loaded the alias from his
workstation and verified the same version, source run, and six flags.
[Independent retrieval receipt](https://github.com/onlyronnie/ST1519-CA1-SPBuy/pull/376#issuecomment-7257564190)

## Current champion

The team approved Elan V2 after round 2, using `base_selection_val_v1` for
the second time. Both finalists clear the 0.60 recall floor. V2 ranks first
by precision and generates 101 fewer reviews and 79 fewer false alarms,
with 22 additional missed frauds on the selection set.

| Field | Value |
| --- | --- |
| Student | Elan |
| Candidate/model version | `elan-hgb-v2` |
| Registered model name | `spbuy-fraud-elan-hgb` |
| Registered version | `2` |
| Original run ID | `dbde01e5547749c3bcecf7d29432b3b4` |
| Original logged-model URI | `models:/m-93f1a4fae5474148b684442c6b0fee58` |
| Registered-version URI | `models:/spbuy-fraud-elan-hgb/2` |
| Champion alias URI | `models:/spbuy-fraud-elan-hgb@champion` |
| Fitted threshold | `0.576293147187816` ([evaluation evidence](evidence/elan_v2.json)). The registry tag `0.576293` is rounded. |
| Rank 2 and rollback | `models:/spbuy-fraud-elan-hgb/1`, run `49774918321f4ccaac14f2dd34d555bd` |

Both versions loaded and matched their original probe results. The alias
resolved to version 2 and the original V2 run, with the same predictions.
To roll back after team approval, verify version 1 by its full version URI
and original run ID, then use the [promotion procedure](champion_promotion.md)
to move the alias back and verify the readback.

[Team decision](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/200#issuecomment-7258381385) · [Registry receipt on #199](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/199#issuecomment-7258501451) ·
[Machine-readable receipt](evidence/pbi26_champion_promotion.json).
[Independent post-restart retrieval](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/199#issuecomment-7259295540)
verified both versions and the champion alias. Version 1 remains available
for rollback. [Restart and persistence verification](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/242#issuecomment-7259295800)
records the separate persistence result.

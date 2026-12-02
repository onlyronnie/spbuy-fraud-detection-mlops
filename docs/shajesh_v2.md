# Shajesh V2 bounded forest

Task [#192](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/192) under
[PBI-25 #37](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/37).

## Baseline and dependency

The implementation is stacked on unmerged #365 at
`bc708b7665ace2592cb55c755f3563cd0cf541ed`. Review the V2 changes against
`codex/shajesh-tree-v1`. The V2 branch reuses my own V1 preprocessing,
threshold rule, metric helper and fitted prediction wrapper. The shared
source loader now accepts an explicit training-only reference list while
the V1 command retains its existing train/selection path.

The #365 Decision Tree is provisional. #365's review requests a team decision,
and the #170 comparison records both the earlier #358 logistic regression and
the proposed tree. #171 has no recorded decision accepting #365. Successful
retrieval of the tree verifies the artifact. The team still needs to record
that **#365's shajesh-tree-v1, run 98b706d480184199825fe1392e6c6dc4, is
Shajesh's official V1 for the V1-to-V2 comparison**. If it chooses #358 instead,
review the forest experiment against that baseline before evaluating.
[#365 review](https://github.com/onlyronnie/ST1519-CA1-SPBuy/pull/365)
· [#170 comparison](https://github.com/onlyronnie/ST1519-CA1-SPBuy/blob/bb53985/docs/v1_comparison.md)
· [#171 decision record](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/171)

## Experiment

The V1 diagnosis found 5,388 of 5,870 missed frauds in MY/PH and 25,224
of 25,884 false alarms in BD/PK. Country contributed about 73.5% of
the tree's fitted impurity importance. The documented hypothesis is that
averaging trees with feature subsampling may improve within-country
discrimination and reduce unnecessary reviews. [Diagnosis](model_diagnostics/shajesh.md)

The entrypoint is `src.ml.models.shajesh_v2:train`, model version
`shajesh-forest-v2`. It compares 8 and 16 trees using the same five safe
features and customer-grouped folds. The starting bounds are depth 6,
minimum leaf 200 and minimum split 400, inherited from the provisional tree.
Both forests use Gini, balanced class weights, bootstrap sampling, square-root
feature subsampling and one worker. The configured seed is 42.

Each fold fits its own imputer and encoder on fold training rows. Unseen
categories are ignored by the encoder. For each forest size, the shared
threshold rule maximizes pooled out-of-fold precision at the configured recall
floor. The winning size maximizes that precision, with ties going to the
smaller forest. MY/PH/BD/PK fold metrics are diagnostics. The procedure
refits the selected size on training rows, then applies the locked threshold
to the unchanged selection reference only in authorized evaluation mode.
The joblib artifact exposes `predict_proba()`, `classes_` and
threshold-preserving `predict()` on the same engineered feature interface as V1.

## Commands

From the V2 worktree:

```powershell
python -m pip install -r requirements-models.txt
python -m unittest tests.test_shajesh_v2 tests.test_shajesh_v1 tests.test_v1_input_identity tests.test_training_contract tests.test_model_runner -q
python -m scripts.train_shajesh_v2 --synthetic-training-only --artifact-dir artifacts/shajesh/v2/profile-192
```

For an authorized representative training-only profile, supply the approved
base input and reference directories. The loader verifies the raw source
hashes and opens only the approved training reference.

```powershell
python -m scripts.train_shajesh_v2 --training-only --data-dir <approved-base-dir> --reference-dir <approved-reference-dir> --artifact-dir artifacts/shajesh/v2/base-training-profile
```

After the team records its baseline decision, reviews the training budget and
reconciles the selection-use policy, attach the actual #171 decision in a
private copy of the approved evaluation config. Add `shajesh_v1_decision`
with `model_version` set to `shajesh-tree-v1` and `evidence_url` pointing to the
actual #171 decision comment. This input is an evidence pointer for human
review. The program checks its shape and expected baseline identity.
Use a fresh artifact directory and evaluate once on the agreed reference:

```powershell
python -m scripts.train_shajesh_v2 --data-dir <approved-base-dir> --reference-dir <approved-reference-dir> --evaluation-config <decision-backed-config.json> --artifact-dir artifacts/shajesh/v2/official-run
```

The current config has no baseline decision. The default evaluation command
exits 2 before loading data, and the runner entrypoint returns
`BASELINE_DECISION_PENDING`. No approval link has been added to the repository.

## Executed evidence

On Windows 11 build 26200, using Python 3.13.3, scikit-learn 1.9.1,
pandas 3.1.1, NumPy 2.5.5 and joblib 1.6.0, the targeted command ran
**37 tests in 8.041 s**, all passing. Tests cover the config gate, customer
overlap, fold imputation, unknown categories, contract result checks, artifact
hash/reload, score/threshold parity and the selection-free training loader.
A fresh Python process also reloaded the profile artifact and confirmed
`predict(X) == (predict_proba(X)[:, 1] >= threshold)` on synthetic probes.

Code `09c0ce3eda9ecaa979fe14541638df69696363d2`, clean tracked tree.
The profile used 4,096 synthetic training rows, five grouped folds and zero
selection rows. Dataset identity `synthetic-shajesh-v2-fold-profile` has fixture fingerprint `fec33d187533b9a1dc1af12eca1e61dc9d48eee9ecdeb460953bdf13411adab5`.
The config was `base-evaluation-v1`, SHA-256
`f8ddd793a2bc9d8b42e1f5e9030310654d695c46d2775e62816b6e8b53bf1534`,
with approved membership hash
`4192f291d2d213034078a2bdc21af816647a039bec1fb1d4b1099668ba52c879`.
That reference was metadata only in the synthetic run.

| Profile step | Wall seconds |
| --- | ---: |
| 8-tree folds and OOF summary | 0.145653 |
| 16-tree folds and OOF summary | 0.194916 |
| Selected 16-tree refit | 0.028680 |
| Entire training function | 0.404575 |
| CLI through artifact save and reporting | 0.498259 |

The synthetic profile chose 16 trees with threshold 0.5328766259326144.
This choice applies to the synthetic data. The representative training folds
will determine the official settings and threshold. The approved base inputs
were absent from the available checkouts. No representative fit, official
selection scoring, V1-to-V2 result, final-test access, MLflow write, registry
change, shared RDS write or eight-model rehearsal was performed. The next
integration step after model review and the authorized comparison is to add
the exact V2 entrypoint and version to the required production manifest.

## Representative training-only follow-up

The base CSVs were found in Downloads and independently SHA-256 checked
against `config/model_evaluation.json`. All three matched. The existing
approved generation command reproduced the 949,872 joined rows, original
dataset version `0403e312184d0caa4839e60c9d7481f30700811bc59ac8229d07606f04bad14e`,
reference membership `4192f291d2d213034078a2bdc21af816647a039bec1fb1d4b1099668ba52c879`
and all expected reference-file hashes. The training CSV hash was
`aeefa9c8904eff8e057de1d679ec924666119101c58f1f08eaf8e10f05540b26`.
The frozen label-free customer export had 622,097 groups and matched
`21386d9edce20e36e038dc8be54644afea0cce00371e5326ed0c30f727598e58`.
No split was changed. Private reference membership and artifacts are in the
ignored directories below.

```powershell
$base = '<directory containing the three approved *_base.csv files>'
$references = 'data/processed/approved_reproduction_192'
python -m scripts.prepare_evaluation_references --data-dir $base --output-dir $references --evaluation-config config/model_evaluation.json
python -m scripts.train_shajesh_v2 --training-only --data-dir $base --reference-dir $references --evaluation-config config/model_evaluation.json --artifact-dir artifacts/shajesh/v2/representative-training-only-192
```

The profile ran on `afa8451e3784c5147d279c5e4a9bf2e31dd1b3bd` with clean
tracked files, Windows 11 build 26200, Python 3.13.3, 28 logical CPUs and
one forest worker. Versions were scikit-learn 1.9.1, pandas 3.1.1, NumPy 2.5.5
and joblib 1.6.0. The profile used seed 42, five customer-grouped folds
and **665,486 approved training rows**. There were zero selection predictions.

| Profile step | Seconds |
| --- | ---: |
| Source hash checks, clean/join and training reference load | 39.409712 |
| 8-tree grouped folds and OOF summary | 12.286262 |
| 16-tree grouped folds and OOF summary | 20.802414 |
| Selected 16-tree refit | 4.764926 |
| Entire training function | 40.359675 |
| CLI through artifact save and reporting | 79.879688 |
| Subprocess wall including Python startup | 81.967983 |

The 8-tree fold times were 2.395, 2.361, 2.418, 2.392 and 2.375 seconds.
The 16-tree fold times were 4.057, 4.015, 4.194, 4.097 and 4.086 seconds.
Training OOF precision and recall were 0.271169/0.600279 for 8 trees and
0.274093/0.601936 for 16 trees. The profile chose the 16-tree forest and
threshold 0.6305520700533178 on the approved training rows. These results
remain provisional. A process snapshot during training observed a Python
worker peak working set of 1,190,662,144 bytes (about 1.11 GiB).
The continuous sampler tracked the Windows venv launcher, so a full-run
worker peak is unavailable.

A fresh process verified the representative artifact's SHA-256
`7fbadcdf6d45987c7c5b7d940d8d337017294b3caf1bd23e01e543d7b62c5c7e`,
reloaded it in 0.011994 seconds and confirmed threshold parity on 64
synthetic probes, including an unseen category. The ignored
`artifacts/shajesh/v2/representative-training-only-192/profile_summary.json`
records the complete fold timings and reload check.

Repeating the documented official command with the verified source and
reference paths still exited 2 before loading data. The approved config
was readable and lacks `shajesh_v1_decision` because #171 has no recorded
decision accepting #365. No setup code change was needed. The request in
[#365](https://github.com/onlyronnie/ST1519-CA1-SPBuy/pull/365#issuecomment-7180030588)
is still awaiting an answer. The profile did not score selection, open
the sealed final test for analysis or contact shared training services.

## Recorded baseline and approved-base evaluation — 28 November 2026

Shajesh designated the #365 tree (run 98b706d480184199825fe1392e6c6dc4)
and reported that Ronnie and Titus supported it in chat. Elan previously
preferred the earlier LR and raised that its selection result was known
before the model switch. The graded top-two and champion decisions remain
pending. The team selection-round count is unknown and unchanged.
[#171 designation](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/171#issuecomment-7240187480)

The forest used 665,486 training rows and five grouped folds per size.
Seed 42 chose 16 trees and threshold 0.6305520700533178 from training.
The forest was scored once on 142,034 frozen selection rows.

| Candidate | Precision | Recall | F1 | TP | FP | FN | TN |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Earlier LR #358 | 0.269796 | 0.598531 | 0.371937 | 9,455 | 25,590 | 6,342 | 100,647 |
| Designated tree #365 | 0.277205 | 0.628410 | 0.384708 | 9,927 | 25,884 | 5,870 | 100,353 |
| Forest #380 | 0.277975 | 0.594733 | 0.378869 | 9,395 | 24,403 | 6,402 | 101,834 |

The forest reduced false alarms by 1,481 and missed 532 more frauds.
Its recall fell below 0.60 and its F1 declined. The tree remains the
eligible comparison baseline. The forest remains the contributed V2.
No threshold changed after selection. The final-test reference stayed sealed.

At ad12c91 on Windows 11/Python 3.13.3, the CLI took 129.902 s through
artifact save and reporting. Input checks and preparation took 69.896 s.
Eight-tree folds took 16.700 s, 16-tree folds took 29.430 s, the refit
took 6.953 s and selection scoring took 0.438 s. The fitted SHA-256
matched the representative training-only artifact.
[Aggregate evidence](evidence/shajesh_v2_base_evaluation.json)

Use the training command above with the recorded decision-bearing config
and a new artifact directory when a new evaluation is authorized. To log
the original fit, configure MLFLOW_TRACKING_URI privately and run:

```powershell
python -m scripts.log_shajesh_v2 --result artifacts/shajesh/v2/official-base-20261128/result.json
```

The command verifies the original hash and reuses a verified finished run
with the same logging identity.

### Verified base V2 publication

The saved candidate is published in experiment 8, run
`267d69beb94e40ce81feb51ccf66ebb2`, linked model
`models:/m-945ebd65a7334cc7938437a3219a7c03`. A read-only recheck verified
the logging identity, recorded metrics, original fitted SHA-256 and linked
model reload. Independent teammate retrieval remains requested.

```powershell
mlflow artifacts download --run-id 267d69beb94e40ce81feb51ccf66ebb2 --artifact-path fitted/model.joblib
```

Use the configured team tracking URI. The fitted SHA-256 is
`7fbadcdf6d45987c7c5b7d940d8d337017294b3caf1bd23e01e543d7b62c5c7e`.
The forest remains below the recall floor. An earlier approved logger
attempt failed while the shared endpoint timed out. The verified
publication reused the saved fit without training or scoring again.

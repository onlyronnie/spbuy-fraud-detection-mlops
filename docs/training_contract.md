# Proposed shared student-model training contract

Tasks #221 and #222, parent #45. Owner: Shajesh.
Status: TEAM-ACCEPTED interface decision, recorded 25 November 2026. Elan confirmed directly; Shajesh reports Veron/Titus confirmed in person and instructs proceeding. This is not a claim of four self-authored GitHub comments or command runs. Code review/merge remains separate.
This interface deliberately accepts explicit partitions/config so it can be
reviewed without inventing a team split or choosing another student's model.

## Input

Each student implements `train(request: TrainingRequest) -> dict` in their own
`src/ml/models/<student>_v1.py` (and separately contributed versions).
The shared demo is infrastructure only and must not be submitted as a student's V1.
Real V1/V2 model requests must always set `demonstration=False`; demo mode must never bypass production protocol approval.

The canonical selection-reference ID is `base_selection_val_v1`, matching
PBI-18's manifest membership and `candidate_base_selection_val_v1.csv` filename.
The `candidate_` filename prefix and manifest status mark unapproved artifacts;
they are not part of `evaluation_config['selection_reference']`. Finalization
changes approval status, not the agreed reference ID or membership.

| Field | Required meaning |
| --- | --- |
| student_id | Named owner of the independent model, not inferred from Git author |
| model_version | Stable algorithm/version identifier |
| train | Clean labelled training DataFrame with composite order/customer IDs and PBI-06 source columns |
| selection | Separate clean selection-validation DataFrame; never final-test data |
| evaluation_config | Approved protocol version, selection reference, named approval links, numeric minimum_recall and group policy |
| seed | Nonnegative integer; record all estimator/random-source seeds |
| dataset_version | Reproducible cumulative data identity/fingerprint and source provenance |
| artifact_dir | Caller-provided ignored output directory; no credentials in paths |
| demonstration | True only for clearly identified synthetic infrastructure exercises |

`validate_request()` rejects missing columns/identity, duplicate order keys,
invalid labels, a missing class, order overlap and (by default) customer-group
overlap. Production use requires status approved, base_selection_val_v1 and
four named GitHub approval links. Links are evidence pointers, not proof of
approval authenticity: the team/runner must inspect them and verify the exact
protocol/reference hashes. No flag can substitute for actual human approval.
The caller resolves frozen references, excludes final-test IDs/customer groups,
and verifies dataset provenance before constructing the request. The validator
cannot prove those facts from two arbitrary frames alone. The final-test frame
is intentionally absent from this interface.

## Fitting and evaluation

Call the deterministic `build_features()` on each partition. Fit learned
imputation, scaling, encoding, feature selection and resampling ONLY inside the
student's training Pipeline and separately in each approved training fold.
Transform selection without refitting. Do not fit on combined data, encode
categories before splitting, or use refund/target/unverified history fields.

Use the approved threshold/validation method and report fraud precision, recall,
F1 and confusion counts TN/FP/FN/TP at labels [0,1]. No predicted positives means
precision zero, not an exception or inflated score. A missing fraud class must
not silently qualify a model. The learner may succeed technically even if it
fails the recall floor: the later selection stage determines eligibility.

## Output and errors

Return a JSON-serializable dict with contract_version, student_id, model_version,
dataset_version, status, metrics, artifact, error and demonstration. A success
has finite metrics, integer confusion counts, error=null and a fitted artifact
path plus SHA-256. A failure has metrics=null, artifact=null and a stable
`error.code`; do not include raw exceptions, rows, credentials or connection URLs.
Supported demo failure codes: INVALID_REQUEST, DEMONSTRATION_FAILURE and
ARTIFACT_EXISTS. The runner must also check returned identities against its
request, verify artifact hash/existence/loadability and keep per-task timing.
Do not load untrusted pickle/joblib artifacts.

Example success shape (illustrative; actual demo output is recorded separately):

```json
{"contract_version":"training-contract-v1-proposal","student_id":"shared-demo",
 "model_version":"dummy-v1","dataset_version":"synthetic-contract-demo-v1",
 "status":"success","metrics":{"precision":0.0,"recall":0.0,"f1":0.0,
 "true_negatives":3,"false_positives":0,"false_negatives":3,"true_positives":0},
 "artifact":{"path":"artifacts/contract_demo/dummy_pipeline.joblib","sha256":"<actual hash>"},
 "error":null,"demonstration":true}
```

A failure uses the same identity fields with status=failure, metrics=null,
artifact=null, error={"code":"DEMONSTRATION_FAILURE"}, demonstration=true.
Individual scripts also record model class/settings, feature list, seed,
threshold, protocol/reference identity and library versions in their run
metadata/MLflow. Never report the dummy's metrics as fraud-model quality.

## Runnable example and checks

From the repository root with requirements installed:

```powershell
python -m scripts.demo_training_contract --artifact-dir artifacts/contract_demo/run1
python -m scripts.demo_training_contract --artifact-dir artifacts/contract_demo/run1 --fail
python -m unittest discover -s tests -p test_training_contract.py -v
```

The first command exits 0, fits a DummyClassifier inside a train-fitted numeric/
categorical Pipeline, saves a loadable fitted artifact, and returns success JSON.
The forced failure exits 1, returns failure JSON and writes no artifact. A repeat
success at an existing path returns ARTIFACT_EXISTS rather than silently replace
reviewed evidence. Use a new run directory. Synthetic customer/order IDs are
nonoverlapping between the two partitions. The tests reload the artifact, check
train-only median/category state against held-out sentinels, and exercise CLI
exit codes and structured failures. No database, AWS or MLflow access is needed.

## Confirmation register

| Student | Evidence | Link |
| --- | --- | --- |
| Elan | Own dated GitHub interface confirmation | [25 Nov](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/223#issuecomment-7137993748) |
| Shajesh | Own instruction to proceed, recorded on GitHub | [Decision](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/223#issuecomment-7153038184) |
| Veron | In-person confirmation reported by Shajesh; no independent demo run claimed | [Report](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/223#issuecomment-7153038184) |
| Titus | In-person confirmation reported by Shajesh; no independent demo run claimed | [Report](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/223#issuecomment-7153038184) |

Accepted interface code is 9f9598c; this decision update changes no function or
reference name. The team proceeds under the recorded evaluation decision.
Automated verification stays separate from personal execution evidence; this
register does not claim Veron/Titus posted comments or ran the demo.
Actual code review/merge remains required.

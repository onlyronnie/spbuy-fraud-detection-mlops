# Training contract demonstration evidence

Prepared on 24 November 2026 for #221/#222, parent #45; base 7422946.
No independent student's model, live MLflow run or team approval is claimed.

## Checks

- Ten focused contract tests pass, including fitted artifact reload, held-out
  sentinel exclusion from learned medians/categories, malformed metadata,
  partition leakage, invalid labels, protected artifact paths, nonfinite metrics,
  structured failure and actual CLI JSON/exit codes.
- The final complete offline suite passes 83 tests. Three live RDS cases are
  excluded. The inherited dangling GIT_CONFIG_COUNT override was removed only
  from the test process environment so the unchanged .env-ignore test could run.
- No database writes, AWS modifications or final-test evaluations were run.

## Actual runnable example output

`python -m scripts.demo_training_contract --artifact-dir artifacts/contract_demo/review_v1`
exited 0. The synthetic DummyClassifier predicted class 0 for six held-out
examples: TN=3, FP=0, FN=3, TP=0; precision/recall/F1=0.0. This intentionally
uninformative learner demonstrates the interface and is not a fraud solution.
Its artifact was saved at artifacts/contract_demo/review_v1/dummy_pipeline.joblib
with SHA-256 1b1b1a79c3972f99970024f7ebdf9b3382d07e5bc71ca6e541ec0acb793b31e3.
Binary hashes may differ with installed versions; verify each generated artifact
against its own recorded hash. No binary artifact is committed.

The same command with `--fail` exited 1 and returned:

```json
{"contract_version":"training-contract-v1-proposal","student_id":"shared-demo",
"model_version":"dummy-v1","dataset_version":"synthetic-contract-demo-v1",
"status":"failure","metrics":null,"artifact":null,
"error":{"code":"DEMONSTRATION_FAILURE"},"demonstration":true}
```

No artifact is created by the failure path. Both outputs are machine-readable
and validated; no credentials or row-level input is emitted.

## Remaining team decisions

The code/documentation are submitted for implementation review. PBI-18's actual
split/floor approvals remain external prerequisites for production use. #223
requires each of Shajesh, Veron, Elan and Titus to run the demo and post a dated
personal confirmation against this interface version. Automated runs here do
not count as those confirmations. Keep the parent and confirmation task open;
do not start assessed V1 training on this proposed configuration.

## Review follow-up on 24 November 2026

Elan requested a shared reference name and an explicit production/demo boundary.
The contract now documents base_selection_val_v1 as the canonical ID and
candidate_base_selection_val_v1.csv as the proposed artifact filename. A real
V1/V2 must never set demonstration=True. A new regression test verifies the
canonical reference is accepted with the required metadata and rejects the old
mismatched filename. Synthetic approval pointers are test fixtures, not actual
team confirmations. The updated 11 focused tests and full 84-test offline suite
passed; three live RDS cases remain explicitly excluded. The earlier CLI sample
output remains applicable because learner behavior did not change.

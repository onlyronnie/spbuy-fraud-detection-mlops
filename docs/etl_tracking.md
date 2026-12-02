# Shared ETL model logging — implemented contribution for Titus's review

Shajesh contribution to #87/#48; shared PBI-35 owner/reviewer Titus. Prepared
25 November 2026. Uses the existing team MLflow service, not an individual AWS
deployment. No AWS CLI/profile/keys are needed by the tested artifact proxy.

## Behaviour

`src.ml.tracking.log_model(result, context)` accepts a successful PBI-33a result
and versioned batch/execution/task context. It verifies the fitted-file hash,
reloads the trusted project artifact, requires real model settings, then logs:

- Readable `batch-<batch>_etl-<execution>_<student>_<model-version>` run name.
- Batch/execution/student/model/dataset identity, protocol/reference version,
  artifact/settings/source hashes and measured training seconds.
- Parameters, fraud precision/recall/F1/confusion counts, original fitted file,
  fitted MLflow model and aggregate evaluation metadata.

No training/selection DataFrames or real prediction examples are uploaded.
Settings come from result['parameters'], fitted metadata, or Veron's reviewed
result.details settings; the owner result is never mutated.
missing/non-JSON settings cause an explicit failure instead of invented values.
Only Python source under src/ is bundled; caches, credentials and datasets are
excluded. The bundled-source fingerprint is rechecked before upload. Artifact
files are trusted outputs from reviewed repository code, not arbitrary downloads.

After logging, the adapter verifies FINISHED status, metadata/metrics, the exact
downloaded original-file hash, model-to-run linkage and model loadability through
the logged-model ID (`models:/m-...`). It returns success only after these pass.
It does not use the problematic `runs:/.../model` path, register a model or alter
a champion. The logged-model label `model` is not a registered-model name.

Real ETL runs use experiment `spbuy-etl-models`; explicit demonstrations use
`spbuy-etl-integration-tests` and purpose `infrastructure-test`. All models from
one execution can be filtered by `tags.etl_run_id`. A content identity prevents
serial retries from duplicating a verified completed upload. Existing running
or ambiguous duplicate finished attempts fail explicitly; failed attempts remain
visible. This is not distributed exactly-once execution or an automatic recovery
of an unknown in-progress upload.

The surrounding ETL retains training-success versus logging-success separately,
attempts the other successful model uploads after a failure, and returns overall
failure for mandatory logging failure. It never claims an analytics data commit
was undone by a later MLflow outage. MLflow itself writes its expected metadata
and artifact storage; the live tests below did not write analytics RDS records.

## Actual live evidence

The shared endpoint returned health 200/OK and version 3.18.0 in about 0.5 s.
Shajesh's original graded V1 was still FINISHED and matched its original
identity, metrics, fitted hash and synthetic predictions. Elan's original V1
passed 10/10 checks from a temporary directory with isolated Python and AWS
credential variables removed, including original hash and inference without
repository imports. This is execution evidence, not formal human approval or
an independently performed restart. Shajesh's own #169 still needs another
student to retrieve his V1.

The live adapter check retained success → forced synthetic training failure →
success. Both successful dummy tasks logged in experiment 5:

| Task | Original run | Logged model |
| --- | --- | --- |
| First synthetic success | a39e810e238743e6b0300ec4afef2db7 | models:/m-3d0c15f6d553469aace2a5826e0c1a7a |
| Last synthetic success | b937db2c0f364282af73863c5e9faeb9 | models:/m-c5b3b2e5a2fb4f138c55666f30543bf2 |

Run filtering returned exactly those two. Retrying the first reused its original
run ID; no duplicate was created. Both artifacts loaded/predicted correctly in
clean temporary `python -I` processes, without repo imports or AWS credentials.
No registry entry changed. These are infrastructure tests, not graded student
models, full ETL success, prediction-quality evidence or interview timings.
Receipts: [etl_tracking_verification.json](evidence/etl_tracking_verification.json);
original-model/service checks: [shared_service_checks.json](evidence/shared_service_checks.json).

The first synthetic attempt `053cc10229814aaab37d56394aebbcf8` failed because
MLflow 3.18 printed an emoji URL to a cp1252 Windows stream before finishing the
run. The adapter now temporarily enables its supported
MLFLOW_SUPPRESS_PRINTING_URL_TO_STDOUT setting and restores the caller's value.
The failed attempt was labelled FAILED with the diagnosed reason and retained.
The correction and setting restoration are covered by regression tests; no
graded run was edited to conceal the failure.

## Reproduction and remaining work

```powershell
python -m pip install -r requirements-etl.txt
python -m unittest discover -s tests -p test_mlflow_tracking.py -v
python -m scripts.verify_etl_tracking --tracking-uri <shared-uri> --manifest config/model_tasks_demo.yaml --output-dir artifacts/new-tracking-check
```

The explicit live command creates labelled synthetic runs; ordinary unit tests
do not contact MLflow. Use matching mlflow==3.18.0 and the recorded dependency
versions. Supply MLFLOW_TRACKING_URI through the environment/.env for normal ETL.
In caller PR #361, this is the default
`--logging-entrypoint src.ml.tracking:log_model`. That caller verifies frozen membership at preflight before download/analytics
DB write. Unknown selection history blocks promotion rather than retraining.
The logger itself is not a partition/approval validator. Neither real history
nor approval authenticity is invented.

Titus should review the shared logging contribution and integration contract.
Real all-contribution training/logging, multi-batch load/recovery, complete timing
and the graded review remain outstanding. #361 remains a draft and #48/#87 are
not marked complete.

### Protocol review follow-up

Production context now requires reference_dataset_version (the fixed base-CSV
hash), separate from result.dataset_version (actual cumulative training input).
Promotion review-gate metadata is retained without modifying the selection-round
ledger. Missing promotion history cannot grant promotion. Eight focused tests
cover these fields plus Veron's result.details settings; ordinary demonstration
identity/retry behaviour is unchanged. These new branches were unit-tested; the
earlier live synthetic receipt predates them and is not a full production fit.

Latest logging-branch regression: 106 offline tests passed; 3 live RDS cases
excluded. This count overlaps the integrated ETL suite and must not be added to it.

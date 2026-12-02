# PBI-17 — Persist and retrieve MLflow model artifacts in S3

Owner: **Titus** · Issue: #17 (PBI-17) · Depends on: PBI-13, PBI-15, PBI-16
Status: **Done, 2026-11-24.** Model files are stored in S3, and a model logged before a full environment rebuild loaded correctly after it.

> No keys or passwords anywhere in this setup: the server uses its instance role.

## 1. What is configured

| Item | Value |
| --- | --- |
| Artifact store | S3 bucket `spbuy-mlflow-artifacts-ca1-6f2a` (Titus's Learner Lab, us-east-1; private, all public access blocked, default encryption), prefix `artifacts/` |
| Setting | Elastic Beanstalk environment property `MLFLOW_ARTIFACTS_DESTINATION=s3://spbuy-mlflow-artifacts-ca1-6f2a/artifacts` |
| Upload route | **Proxy** (`--serve-artifacts`, already on): laptops send artifacts to the MLflow server over HTTP and the server writes to S3. `--artifacts-destination` is set from the property by `entrypoint.sh`. |
| Image | `boto3==1.44.10` added to the Dockerfile (MLflow needs it for S3); version `pbi17-v6` |
| Credentials | None stored. The server uses the temporary credentials of the instance role (`LabInstanceProfile`/`LabRole`). **Laptops need no AWS keys, no `boto3` and no S3 access**, so nothing expiring is embedded in source. |
| Backups | `s3://…/backups/2026-11-24/` (SQLite backup and artifact archive from PBI-16) |

## 2. Tests

| # | Test | Result |
| --- | --- | --- |
| 1 | **Before touching AWS:** the new image run against an S3 mock (`moto`) with the same settings | Model files appeared under `artifacts/1/models/<model id>/artifacts/`; `access_test.py` `log` and `read` passed |
| 2 | **Instance role can write S3** (done in PBI-16): the instance uploaded the backup files to the bucket | OK |
| 3 | **Log from a laptop with no AWS credentials** (`access_test.py log`) against the live server | PASS: run `909c96cefa524aa9a81eb5a73522ad05`, `infra-test-dummy` version 2, alias `test-champion` |
| 4 | **Files are really in S3:** bucket listing | 5 objects under `artifacts/1/models/m-d93448676b764aee9b4dfb9b69e48adc/artifacts/`: `MLmodel` (704 B), `model.skops` (8.9 KB), `conda.yaml`, `python_env.yaml`, `requirements.txt` |
| 5 | **Rebuilt the whole environment** (new instance and container; RDS and S3 untouched) | Server healthy after about 5 minutes |
| 6 | **After the rebuild, read from the laptop** (`access_test.py read` for that run ID) | **PASS, 9/9:** run, params and metric found; model file downloaded; model loaded by the run's logged-model ID, by registry version 2 and by the alias, giving correct predictions |

Compare PBI-16, where the same rebuild kept the run and registry but lost the model file.

## 3. About the original V1 and old runs

- **No graded V1 exists yet**, so there was nothing to protect. The PBI's wording ("load original V1 artifacts by run ID from the restored service") was checked with the equivalent test run: its backup was restored on an isolated server and the model loaded (`docs/mlflow_metadata_migration.md` §3).
- **Old model files are gone.** Version 1 of `infra-test-dummy` was logged before S3 was attached, so its metadata is in RDS but its model file was lost in an earlier rebuild. It is a test entry only.
- **Existing experiments need no change.** Their artifact location is the proxy address `mlflow-artifacts:/<id>`, which the server resolves against `MLFLOW_ARTIFACTS_DESTINATION`, so new files from old experiments also go to S3 (checked: the experiment `pbi14-access-test` was created before the switch and its new model landed in S3). The general warning from the ChatGPT conversation applies only to experiments created with a direct `s3://` location.
- **The linked-artifact backup/restore** in PBI-16 covered the container-disk era. Files in S3 now outlive any server replacement; they are not versioned (limitation 3).

## 4. Problems found

1. **`runs:/<id>/model` hangs on S3.** MLflow 3.x stores a run's model as its own entry, so that route looks in a folder that does not exist; the server answers 500 and the client retries for minutes. Use the registry (`models:/name@alias`, `models:/name/version`) or the logged-model ID. `deploy/mlflow/access_test.py` (PBI-14) was changed accordingly and passes on local disk and S3.
2. **A deploy and a property change each restart the app**, so wait for the environment to be Green and idle before testing.
3. The console's property save has a **review dialog** that must be confirmed ("Apply changes").

## 5. Limitations

1. The bucket is in **Titus's Learner Lab account**. If that lab is reset, locked after the credit limit, or removed at the end of term, the model files go with it. Export what must be kept as evidence.
2. **No login and no HTTPS** on the MLflow server: anyone with the address can upload to or download from the bucket through it (`docs/mlflow_architecture.md` §6).
3. **S3 versioning and lifecycle rules are off.** A deleted or overwritten model file cannot be recovered. Enable versioning on the bucket before graded V1 models are logged if this matters.
4. Uploads through the proxy are limited by the Elastic Beanstalk nginx setting (500 MB per request).
5. A teammate's laptop test of this S3 setup is still open (only Titus's laptop has run `log`/`read` after the switch). Any teammate can run the `read` command with the run ID above while the environment is unchanged.

## 6. What this unlocks

Runs, registry entries and model files now all survive a rebuild. V1 logging (PBI-20) can go on this server.

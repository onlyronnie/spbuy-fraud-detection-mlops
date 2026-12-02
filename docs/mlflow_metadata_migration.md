# PBI-16 — Persist MLflow run and registry metadata in RDS MySQL

Owner: **Titus** · Issue: #16 (PBI-16) · Depends on: PBI-08, PBI-13, PBI-15, PBI-36
Status: **Done, 2026-11-24.** Backup and restore test passed, the server now stores into RDS, and a run and registry entry survived a full environment rebuild (section 6). Model files still do not survive; that is PBI-17.

> No passwords in this file. `<…>` marks placeholders.

## 1. Plan (from `docs/mlflow_architecture.md`)

Keep run data and the model registry in the team RDS MySQL (`almlopca1`, schema `mlflow`). Model files move to S3 in PBI-17. This PBI changes only the backend store.

## 2. Backup before any change (done)

The old backend is a SQLite file inside the container. Taken on 2026-11-24 from the live server (`Spbuy-mlflow-env-1`, MLflow 3.18.0) through an SSM Session Manager shell, **while the server kept running**:

| What | How | Size |
| --- | --- | --- |
| Metadata database | SQLite's online backup API (`sqlite3.Connection.backup`), which gives a consistent snapshot without pausing writes | 1,032,192 bytes (`mlflow_backup.db`) |
| Linked artifact files | `tar czf` of `/mlflow/artifacts` taken right after | 1,854 bytes (`artifacts.tgz`) |
| Checksums | `sha256sum` of both files | `backup.sha256` |

Stored in S3: `s3://spbuy-mlflow-artifacts-ca1-6f2a/backups/2026-11-24/` (`mlflow_backup.db`, `artifacts.tgz`, `backup.sha256`). Uploaded by the instance's own role, which also proves **the Elastic Beanstalk instance role can write to S3** (needed for PBI-17).

The backup holds only test data: the PBI-14 infrastructure test (`pbi14-access-test` run `1273290f07a04902883e5b1668f03a2f`, registered model `infra-test-dummy` version 1). No graded V1 had been logged yet.

## 3. Restore test (done, on an isolated server)

To prove the backup is usable, a **second MLflow container from the same image** (same MLflow version 3.18.0) was started on the instance with only the restored files: no access to the live database or artifact folder. Ports were not exposed. Checked inside it:

| Check | Result |
| --- | --- |
| Original run found by its ID `1273290f…03a2f` | Yes, status FINISHED |
| Parameters | `model_type=logistic_regression`, `seed=42`, `n_features=2` |
| Metric | `train_accuracy=0.94` |
| Tag | `purpose=infrastructure-test` |
| Registry | `infra-test-dummy` version 1, linked to that run ID |
| Model file | `models:/infra-test-dummy@test-champion` loads and predicts |

The restore container and the temporary files were removed afterwards. Only the S3 copy of the backup remains.

**To restore for real:** copy `mlflow_backup.db` and `artifacts.tgz` from S3 into a folder, extract the archive there, start the image with `MLFLOW_BACKEND_STORE_URI=sqlite:///<folder>/mlflow.db` and `MLFLOW_ARTIFACTS_DESTINATION=<folder>/artifacts`.

## 4. Migration decision for the old data

MLflow has no built-in SQLite-to-MySQL copy. The old data is one disposable test run, so it is **not migrated**; the verified backup is kept as the record of it. If old runs ever need to be carried over, restore the backup (section 3) on an isolated server and re-log from there. Graded V1 runs must only be logged after the RDS switch.

## 5. Image and configuration changes

| Change | Where |
| --- | --- |
| `pymysql==1.1.1` installed in the image (MySQL driver for `mysql+pymysql://…`) | `deploy/mlflow/Dockerfile`; deployed as version `pbi16-v5` |
| Backend selected by the `MLFLOW_BACKEND_STORE_URI` environment property (already supported by `entrypoint.sh`) | Elastic Beanstalk environment properties |

Also tested locally: the new image starts against MySQL 8.4 and creates its tables and run rows. MLflow printed one connection-refused error while MySQL was still starting and then became healthy, so **RDS must be running before the app starts**.

**The connection string (to be entered by Titus or Elan, never by anyone else, never in Git or chat):**

```
mysql+pymysql://<USER>:<PASSWORD>@almlopca1.cx02ss6okje3.us-east-1.rds.amazonaws.com:3306/mlflow
```

Percent-encode special characters in the password (`@` → `%40`, `:` → `%3A`, `/` → `%2F`, `#` → `%23`).

**Recommended: do not use the RDS master user.** Ask Elan to create a user that can only touch the `mlflow` schema, and use that one:

```sql
CREATE USER 'mlflow_app'@'%' IDENTIFIED BY '<new password>';
GRANT ALL PRIVILEGES ON mlflow.* TO 'mlflow_app'@'%';
```

**Where to enter it:** Elastic Beanstalk → environment `Spbuy-mlflow-env-1` → Configuration → *Updates, monitoring, and logging* → Edit → Environment properties → add `MLFLOW_BACKEND_STORE_URI` → Apply (the app restarts).

## 6. Proof after the switch (done)

The property `MLFLOW_BACKEND_STORE_URI` was entered in the console by Titus (the password never went through Git, chat tooling or the ZIP). Version `pbi16-v5` was running.

| Check | Result |
| --- | --- |
| Server reaches RDS from the Elastic Beanstalk instance | Yes. A read-only query run inside the container with the app's own configured connection showed: driver `mysql+pymysql`, host `almlopca1…rds.amazonaws.com`, database `mlflow`, user `<master user>`, server **MySQL 8.4.11**, **71 tables**. |
| Compatibility on the real RDS (8.4.11, not only the 8.4.13 tested locally) | **Works.** MLflow created its schema and stored runs and the registry there. |
| `access_test.py log` against the switched server | PASS (run `4d8375d3f9c34f99aa850a6cafa54138`, `infra-test-dummy` version 1, alias `test-champion`); the database showed 1 run and that model version |
| **Rebuilt the whole environment** (Actions → Rebuild, new instance and container) | Server healthy again after about 4 minutes |
| After the rebuild: the same run ID | **Found**, status FINISHED, params `model_type=logistic_regression`, `seed=42`, `n_features=2`, metric `train_accuracy=0.94` |
| After the rebuild: registry | `infra-test-dummy` version 1, linked to that same run ID, alias `test-champion` kept |
| After the rebuild: the model **file** | **Lost** (`No such artifact: 'MLmodel'`), as expected: artifacts are still on the container disk until PBI-17 |

Compare section 2: on SQLite the same rebuild emptied everything.

**Important for the team:** the run data now survives a rebuild or a lab-session reset, but only while the RDS stays up and its `mlflow` schema is not dropped. The RDS is in Elan's Learner Lab account; if that lab is reset or the credit runs out, the metadata is gone too (`docs/mlflow_architecture.md` §6). RDS must be running when the app starts.

## 6a. Decision: MLflow connects as the RDS master user (accepted, 2026-11-28)

**MLflow connects as the RDS master user. Accepted for the project; a least-privilege `mlflow_app` user exists but is not used; the master password is rotated after submission.**

- **Why it is accepted (Elan, #347, 28 Nov):** the PBI-16 acceptance criteria only require the backend on RDS with the connection details in settings (not in code or Git), and that is met. The project ends on 30 Nov, and the master password will be rotated after submission, with the team told first.
- **What was done anyway:** Elan created `mlflow_app` on 2026-11-24 with rights on the `mlflow` schema only (checked: it sees only `mlflow`, can read `mlflow.runs`, and `spbuy.orders` gives "SELECT command denied"). The server was not switched to it. The commands are in section 5 if the team changes its mind.
- **The risk that remains:** the MLflow server is public with no login, so anyone who can reach it uses a connection that can change the whole database, including `spbuy`. After submission, either rotate the master password and restart the server with the new value (the old one stops working) or switch to `mlflow_app`.

## 7. Rollback

If the switch fails, delete the `MLFLOW_BACKEND_STORE_URI` property (or set it back to `sqlite:////mlflow/mlflow.db`) and apply; the server goes back to temporary SQLite. The old data can be restored from the backup in section 2.

# PBI-15 — Persistent MLflow tracking and artifact storage

Owner: **Titus** · Issue: #15 (PBI-15) · Depends on: PBI-13
Status: **Decided by Titus, 2026-11-29.** The decisions in section 4 were written on 2026-11-23, put into use in PBI-16 and PBI-17 (RDS for run data and the registry, S3 for model files) and checked in the reviews of #344, #347 and #349.

> No passwords or keys in this file. Values shown as `<…>` are placeholders.

## 1. Evidence: web GenAI conversation

| Item | Value |
| --- | --- |
| Tool | ChatGPT (web) |
| Shareable link | <https://chatgpt.com/share/6b042f9e-f450-83ec-83ee-32c59b279283> |
| Rounds | 5 (limit: fewer than 10) |
| Date | 2026-11-23 |

The five questions asked:
1. SQLite, RDS MySQL and S3: what survives a container or instance replacement?
2. Does MLflow 3.18 support a MySQL 8.4 backend, and which driver does it need?
3. What does `--serve-artifacts` need when artifacts go to S3, and what AWS permissions and credentials does the server need?
4. How do the server and the clients reach S3, and what changes for a laptop that logs a model?
5. What are the security risks of a public MLflow server with no login on Elastic Beanstalk?

The chat page also shows a suggested sixth question (how to enable MLflow's built-in login). It was not sent.

## 2. What the answers said, checked against our setup

| Claim in the conversation | Our check | Result |
| --- | --- | --- |
| SQLite inside a container is lost when the container or instance is replaced; RDS and S3 survive | Tested: logged a run to a local MLflow with a MySQL 8.4 backend, deleted the MLflow container, started a new one on the same database | **Run, parameters, metric and registry entries survived; the model file did not** (artifacts stayed on the old container's disk). So RDS alone is not enough: S3 is needed too. |
| MLflow supports a MySQL backend through `mysql+pymysql://…`; PyMySQL must be installed | MLflow 3.18.0 started and created its tables on MySQL 8.4.13 after `pip install pymysql` | **Works.** Our image does not contain PyMySQL yet (PBI-16). The team RDS runs 8.4.11, a different minor version from the 8.4.13 I tested; the same test must be repeated on the real RDS in PBI-16. |
| MLflow's S3 support needs `boto3` on the server | Not in our image | **Needs adding** (PBI-17). |
| With `--serve-artifacts`, clients send artifacts to the MLflow server over HTTP and need no AWS keys or S3 access | Already how our server works (PBI-12/14); a laptop logged and downloaded a model with only the server URL | **Confirmed for the HTTP route.** The S3 leg (server to S3) is not tested yet (PBI-17). |
| Existing experiments keep their old artifact location after the server setting changes | Our `Default` and `pbi14-access-test` experiments were created with the container-local location | **Plan:** create new experiments after switching, and do not rely on the old ones (they hold test data only). |
| The server reaches S3 with an IAM role, not stored keys | Elastic Beanstalk instances use `LabInstanceProfile` (role `LabRole`) | **Confirmed (PBI-16/17).** The instance wrote backup files to the bucket with its role (no keys), and the MLflow server stored model files there the same way. See `docs/mlflow_artifacts.md`. |
| Use an ECS task role, S3 VPC endpoint, ALB with HTTPS, Secrets Manager | We run a single Elastic Beanstalk instance in the default VPC, and Learner Lab permissions limit what we can create | **Not adopted.** Not tested whether the lab allows them; costs and complexity are not justified for this project. |
| A CVE number and "MLflow UI downloads can use presigned S3 URLs since 3.15" | Not checked | **Unverified.** Not relied on here. We use MLflow 3.18.0 and keep it patched. |

## 3. Options compared

| | SQLite + container-local files (today) | RDS MySQL for run data | S3 for model files |
| --- | --- | --- | --- |
| Survives MLflow container replacement | No | Yes (tested) | Yes |
| Survives Elastic Beanstalk instance replacement (this happened when the lab session ended) | No | Yes | Yes |
| Shared safely by four students | One file, one writer: no | Yes | Yes |
| Extra cost / setup | none | uses the existing RDS (PBI-08) | one bucket, free-tier-level traffic |
| Needs from us | nothing | PyMySQL in the image, the `mlflow` schema on RDS (exists), an RDS password stored only as an environment property | `boto3` in the image, a bucket, role permission |
| Verdict | temporary only (PBI-12) | **Chosen for run data and the model registry** | **Chosen for model files** |

## 4. Decision

**Approved services**
- **Run data and registry:** the team's existing RDS MySQL (`almlopca1`, schema `mlflow`, see `docs/aws_rds_setup.md`).
- **Model files:** S3 bucket **`spbuy-mlflow-artifacts-ca1-6f2a`**, created 2026-11-23 in Titus's Learner Lab, us-east-1, private (all public access blocked, default encryption). Objects will go under the prefix `artifacts/`.
- **Server:** unchanged Elastic Beanstalk environment from PBI-13.

**Access path**
laptop → `http://<EB address>` (HTTP) → MLflow server → RDS (port 3306) and → S3 (instance role). Laptops hold no AWS keys and never contact S3 or RDS directly.

**Configuration** (Elastic Beanstalk environment properties, never in Git or the ZIP; see `docs/mlflow_deploy.md` §3)

| Property | Value |
| --- | --- |
| `MLFLOW_BACKEND_STORE_URI` | `mysql+pymysql://<USER>:<PASSWORD>@<RDS_HOST>:3306/mlflow` (the password is entered only by the person who holds it, in the console) |
| `MLFLOW_ARTIFACTS_DESTINATION` | `s3://spbuy-mlflow-artifacts-ca1-6f2a/artifacts` |
| `--serve-artifacts` | already on in `entrypoint.sh` |
| Image | add `pymysql` and `boto3` (Dockerfile) |

**Order of work:** PBI-16 (RDS backend, with a backup and restore test first), then PBI-17 (S3 artifacts).

## 5. What was verified, and what was not

| Item | Status |
| --- | --- |
| MLflow 3.18 with MySQL 8.4 and PyMySQL | Verified locally on 8.4.13 (not yet on the team RDS 8.4.11) |
| Run and registry survive MLflow container replacement on MySQL | Verified locally |
| Model file does **not** survive without S3 | Verified locally |
| Clients need no AWS keys (HTTP artifact route) | Verified (PBI-14 test on the live server) |
| Team RDS port 3306 reachable from Titus's laptop | Verified (TCP connect, 2026-11-23) |
| Team RDS reachable from the Elastic Beanstalk instance | **Verified** (PBI-16, `docs/mlflow_metadata_migration.md` §6) |
| S3 bucket can be created in the lab | Verified (bucket created) |
| The instance role can write and read S3 objects | **Verified** (PBI-16 backup upload; PBI-17 model files written by the server and read back after a rebuild) |
| IAM policy scoped to one bucket/prefix | **Not tested.** `LabRole` is fixed by the lab; we cannot create our own role. |
| TLS / login / allowed hosts | Allowed hosts verified (PBI-13). TLS and login are not in place (section 6). |

## 6. Limitations and security

- **No login and no HTTPS.** Anyone who knows the address can read, write and delete runs, upload files and (once S3 is attached) use the server's S3 access. The conversation rated this high risk. Keep only test data and course work here.
- **The RDS and the S3 bucket are in different Learner Lab accounts** (Elan's and Titus's). If either lab is reset, locked after the credit limit or deleted at the end of term, that data is gone. Export what must be kept as evidence.
- **RDS access is open to the internet on port 3306** (`0.0.0.0/0`, see `docs/aws_rds_setup.md` §2); the password is the only protection.
- **The lab replaces the instance when a session ends** and may not redeploy the app (see `docs/mlflow_deploy.md` §6). With RDS and S3 attached the data will survive that, but the environment still needs a rebuild.
- **Built-in MLflow login** (`mlflow[auth]`) is the right next step. It was not enabled here: it adds an admin account and user credentials that have to be shared with four students and with the interview demo, which needs a team decision first.
- **The password for RDS** is held by Elan. It must be entered into the environment properties by a person, and never put in Git, the ZIP or chat logs.

## 7. Next steps

1. **PBI-16:** back up the current SQLite file and artifacts, test the restore, add PyMySQL, set `MLFLOW_BACKEND_STORE_URI`, repeat the compatibility test on the real RDS, and prove runs and registry entries survive a redeploy.
2. **PBI-17:** add `boto3`, set `MLFLOW_ARTIFACTS_DESTINATION`, prove a laptop can log and download a model that lives in S3 and that it survives a redeploy.
3. Done: the decisions in section 4 were confirmed by Titus on 2026-11-29 (see the status line).

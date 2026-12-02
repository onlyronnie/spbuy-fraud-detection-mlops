# PBI-13 — MLflow on Elastic Beanstalk

Owner: **Titus** · Issue: #13 (PBI-13) · Depends on: PBI-12 (Docker image), PBI-36 (settings)
Status: **Deployed and checked by Titus on 2026-11-23. Teammate checks in section 6 are still open.**

> No passwords or keys in this file. This server has **no login** and is reachable by anyone who knows the address (HTTP only). Put test data in it only, until PBI-16/17 and an access plan exist.

## 1. What is deployed

| Item | Value |
| --- | --- |
| URL | `http://spbuy-mlflow-env-1.eba-qfme5d22.us-east-1.elasticbeanstalk.com` |
| Application / environment | `spbuy-mlflow` / `Spbuy-mlflow-env-1` (ID `e-snfcb589dt`) |
| Account / region | Titus's AWS Academy Learner Lab, us-east-1 (N. Virginia) |
| Platform | Docker running on 64bit Amazon Linux 2023 (platform version 4.14.4) |
| Environment type | Single instance (one EC2 instance, no load balancer) |
| Instance type | **t3.medium** (2 vCPU, 4 GiB) — see section 5 for why not t3.small |
| IAM | service role `LabRole`, instance profile `LabInstanceProfile` (Learner Lab roles; no roles created) |
| Application version | `pbi13-v4` (source: `deploy/mlflow/dist/spbuy-mlflow-eb.zip`) |
| MLflow | 3.18.0 (pinned in the Dockerfile; clients must use the same version) |
| Storage | SQLite file and artifact folder **inside the container — temporary** (see `docs/mlflow_setup.md` §5). PBI-16 and PBI-17 replace this. |
| Logs | Streamed to CloudWatch Logs (7 days), so they can be read even if the instance hangs |

## 2. What is in the source bundle

`deploy/mlflow/make_eb_bundle.py` builds `deploy/mlflow/dist/spbuy-mlflow-eb.zip` from an allow-list of three files (so no `.env`, secrets or test files can be included). The same sources always give the same ZIP.

| File in ZIP | Purpose |
| --- | --- |
| `Dockerfile` | MLflow 3.18.0 image, non-root user, `MLFLOW_SERVER_ENABLE_JOB_EXECUTION=false` |
| `entrypoint.sh` | Starts the server from environment variables (table below) |
| `.platform/nginx/conf.d/proxy.conf` | Raises Elastic Beanstalk's nginx request limit from 1 MB to 500 MB (otherwise model uploads fail with HTTP 413) |

```powershell
python deploy/mlflow/make_eb_bundle.py
```

## 3. Settings (Elastic Beanstalk environment properties)

All settings are environment variables, so nothing is edited in the image and no secret is in the ZIP.

| Variable | Set now | Default | Purpose |
| --- | --- | --- | --- |
| `MLFLOW_ALLOWED_HOSTS` | `*.elasticbeanstalk.com,localhost:*,127.0.0.1:*` | (MLflow default) | Host names the server accepts. Without it MLflow answers the Elastic Beanstalk address with HTTP 403. |
| `MLFLOW_BACKEND_STORE_URI` | set (RDS MySQL, PBI-16; contains a password, entered only in the console) | `sqlite:////mlflow/mlflow.db` | RDS MySQL connection string |
| `MLFLOW_ARTIFACTS_DESTINATION` | `s3://spbuy-mlflow-artifacts-ca1-6f2a/artifacts` (PBI-17) | `/mlflow/artifacts` | Artifact store |
| `MLFLOW_SERVER_CORS_ALLOWED_ORIGINS` | `http://spbuy-mlflow-env-1.eba-qfme5d22.us-east-1.elasticbeanstalk.com` | (localhost only) | Lets the MLflow web page call its own server. Without it every browser request got HTTP 403 "Cross-origin request blocked" (run lists, Compare view and logged models failed; Python clients were unaffected). Read directly by MLflow, so no code change. Other websites stay blocked. Must be the exact address with `http://`, no trailing slash. |
| `MLFLOW_WORKERS` | not set | `2` | Server worker count |

Change a property in the console: **Configuration → Updates, monitoring, and logging → Environment properties → Edit**. Applying it restarts the app.

## 4. Verification (2026-11-23, from Titus's laptop)

| Check | Result |
| --- | --- |
| `GET /health` | `OK`, HTTP 200, about 0.5–0.7 s, stable across repeated probes |
| `GET /version` | `3.18.0` |
| UI `GET /` | HTTP 200 |
| API `POST /api/2.0/mlflow/experiments/search` | HTTP 200, lists the `Default` experiment |
| Same API call with `Host: evil.example.com` | HTTP **403** (host protection works) |
| `python deploy/mlflow/smoke_test.py <URL>` | `retrieved params, metric and artifact OK`, exit 0 |
| 5 MB artifact upload and download | uploaded and downloaded, bytes identical (proves the nginx limit change) |
| Server still healthy after the tests | `/health` HTTP 200 |

## 5. Problems found while deploying

These cost several hours, so they are recorded here.

1. **MLflow 3.18 starts about 8 extra "job runner" processes** (about 240 MB each, roughly 3 GB in total) for GenAI features we do not use. On a **t3.small (2 GiB)** the server answered a few requests and then stopped responding, and Elastic Beanstalk still showed Green. Fix: `MLFLOW_SERVER_ENABLE_JOB_EXECUTION=false` in the Dockerfile. Measured locally: about 2 GB before, about 576 MB after.
2. **Deploying a fix onto an instance that is still running the old image hangs.** The old container fills the memory while the new image is built, so the deploy never finishes and the console blocks log requests and most actions. A replacement instance starts the *old* image again, so it repeats. What worked: terminate the environment and create a new one directly from the fixed bundle.
3. **t3.medium (4 GiB)** was chosen for headroom, since building the image on the instance and running MLflow at the same time is memory-hungry.
4. **Elastic Beanstalk's "Green" does not mean the app is answering.** With Basic health reporting it only checks the instance and Auto Scaling. Check `/health` yourself.
5. **MLflow rejects unknown Host names** with 403 unless `MLFLOW_ALLOWED_HOSTS` is set (wildcards such as `*.elasticbeanstalk.com` work).
6. **The Learner Lab cannot create IAM roles**, so choose "Use another role" for both roles: `LabRole` and `LabInstanceProfile`.

## 5a. Web UI shows "You do not have permission to access this resource"

The browser sends an `Origin` header, which MLflow checks against `MLFLOW_SERVER_CORS_ALLOWED_ORIGINS`; Python clients send none and are not checked. If the UI shows that error or empty run lists, check the property exists and matches the address in the browser exactly (`http://…`, same host). If the address ever changes (a new environment), update the property. Found and fixed 2026-11-25.

## 6. Redeploy and restart

**Restart the app (settings unchanged):** Environment → Actions → **Restart app server(s)**.

**Deploy a new version of the bundle:**
1. `python deploy/mlflow/make_eb_bundle.py`
2. Environment → **Upload and deploy** → choose `deploy/mlflow/dist/spbuy-mlflow-eb.zip` → give a new version label (for example `pbi13-v5`) → **Deploy**.
3. Wait until the environment shows **Ready** and `/health` returns 200 (allow about 3–5 minutes).
4. Run `python deploy/mlflow/smoke_test.py <URL>`.

**Do not:**
- Change the instance type back to t3.small or t3.micro.
- Re-enable MLflow job execution.
- Deploy again while the environment still says "updating".

**Redeploying empties MLflow.** All runs and artifacts are lost until PBI-16/17 are done (see `docs/mlflow_setup.md` §5). Back up anything you need first.

**Credit and lab sessions:** the environment uses Learner Lab credit while it exists. A Learner Lab session lasts about 4 hours; after the session ends or is restarted, check `/health` before relying on the server (I have not tested what happens to the instance between sessions). Terminate the environment if it is not needed for several days.

## 7. Checklist

- [x] Environment is healthy and `/health`, UI and API answer
- [x] Settings are environment properties; nothing secret is in the bundle or in Git
- [x] Source bundle and builder script are saved in `deploy/mlflow/`
- [x] Smoke test passed against the deployed URL; large upload works
- [ ] Four team members open the UI and run the smoke test from their own laptops (record names and dates here)
- [ ] A second teammate follows section 6 to redeploy and records the result and any missing steps here

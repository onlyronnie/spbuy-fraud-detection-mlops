# PBI-12 — Docker MLflow service

Owner: **Titus** · Issue: #12 (PBI-12)
Status: **Ready for review — Titus, 2026-11-23.**

> No passwords or secrets in this file. This setup has no login and holds only throw-away test data, so run it on your own laptop only.

## 1. What was built

| Item | Value |
| --- | --- |
| MLflow version | **3.18.0** (pinned in `deploy/mlflow/Dockerfile` as `MLFLOW_VERSION`) |
| Base image | `python:3.12-slim`, runs as non-root user `mlflow` |
| Image size | about 1.3 GB (the full `mlflow` package pulls in pandas, scikit-learn and others) |
| Port | 5000 |
| Run/metric storage (backend store) | SQLite file `/mlflow/mlflow.db` **inside the container** |
| Artifact storage | folder `/mlflow/artifacts` **inside the container**, served over HTTP with `--serve-artifacts` |
| Health check | Docker calls `/health` every 15 s |

Files: `deploy/mlflow/Dockerfile` (the image) and `deploy/mlflow/smoke_test.py` (logs and reads back a test run).

**Why `--serve-artifacts`:** the client sends artifacts to the server over HTTP (`mlflow-artifacts:/…`) instead of writing to a path it cannot see. Without it, a laptop would try to write to `/mlflow/artifacts` on its own disk.

## 2. Start MLflow locally

Docker Desktop must be running. From the repo root:

```powershell
docker build -t spbuy-mlflow:3.18.0 deploy/mlflow
```

```powershell
docker run -d --name spbuy-mlflow -p 5000:5000 spbuy-mlflow:3.18.0
```

Open the UI at <http://localhost:5000>. Stop and remove it with:

```powershell
docker rm -f spbuy-mlflow
```

## 3. Verify the UI and tracking API

| Check | Command or action | Result on 2026-11-23 |
| --- | --- | --- |
| Container health | `docker inspect -f "{{.State.Health.Status}}" spbuy-mlflow` | `healthy` |
| UI | open <http://localhost:5000> (or `curl -I localhost:5000`) | HTTP 200, MLflow UI loads |
| Health endpoint | `curl localhost:5000/health` | `OK` (HTTP 200) |
| Server version | `curl localhost:5000/version` | `3.18.0` |
| Tracking REST API | `curl -X POST localhost:5000/api/2.0/mlflow/experiments/search -H "Content-Type: application/json" -d "{}"` | JSON listing the `Default` experiment |
| Runs through the API | `…/api/2.0/mlflow/runs/search` with `{"experiment_ids":["1"]}` | returns the test run with its params and metric |

## 4. Log and retrieve a test run

The client package must have the **same version as the server**:

```powershell
pip install mlflow==3.18.0
python deploy/mlflow/smoke_test.py http://localhost:5000
```

The script logs a run named `pbi12-test-run` in experiment `pbi12-smoke-test` with 2 parameters (`model`, `seed`), 1 metric (`recall` = 0.87) and 1 artifact (`hello.txt`). It then reads the run back from the server, checks every value matches, and downloads the artifact and compares its text. Exit code 0 means all of it passed.

Result on 2026-11-23: `retrieved params, metric and artifact OK`, exit code 0 (client MLflow 3.18.0, Python 3.14, Windows). The same run was also returned by the REST API (section 3). The run is visible in the UI under *pbi12-smoke-test*.

## 5. Why this storage is temporary

Both the SQLite file and the artifact folder live in the container's own writable layer. No Docker volume is attached (`docker inspect` shows `Mounts: []`). Test on the same image:

| Step | Runs found in experiment 1 |
| --- | --- |
| Before | 2 (the first smoke-test attempt crashed on a Windows console error after logging, so it left a second run) |
| After `docker restart` (same container) | 2 — data survives a plain restart |
| After `docker rm` then `docker run` (new container) | **0 — everything lost** |

So the data only lives as long as that one container:

- **Redeploying loses it.** Elastic Beanstalk replaces containers on deploys, restarts of the environment and instance replacement, and each new container starts with an empty database and no artifacts.
- **Run IDs and model files disappear together.** Any V1 run ID or registry entry we quote would point at nothing.
- **There is no backup.** One crashed container or a deleted Learner Lab session removes all evidence, and nothing can be recovered.
- **SQLite is a single file with one writer.** It is not meant to be shared by several students logging at once, and it is not a managed database.

Therefore results stored here are only for testing and must **not** be used as long-term evidence. Real evidence needs the persistent backend (RDS MySQL, PBI-16) and artifact store (PBI-17), as chosen in PBI-15. Until then, any V1 run must be backed up as in PBI-20.

## 6. Gotchas

- **Version match:** use `mlflow==3.18.0` on the client. `requirements.txt` currently lists `mlflow` with no version, so a fresh install may get a newer client than the server. Pin it when PBI-46 updates `requirements.txt`.
- **Windows console error:** MLflow prints an emoji. In a default Windows console this raises `UnicodeEncodeError: 'charmap' codec can't encode…` *after* the run is logged. `smoke_test.py` switches the output to UTF-8. In other scripts, run `$env:PYTHONUTF8 = "1"` first.
- **Port 5000 busy:** use `-p 5001:5000` and the URL <http://localhost:5001>.
- **Client setting:** put `MLFLOW_TRACKING_URI=http://localhost:5000` in your own `.env` for local tests (see `.env.example`).
- **Memory:** MLflow 3.18 starts about 8 background "job runner" processes (about 3 GB in total) unless `MLFLOW_SERVER_ENABLE_JOB_EXECUTION=false`. The image now sets this (memory about 576 MB instead of about 2 GB). On a 2 GB server the default made MLflow stop responding.
- **Settings:** the server now starts through `entrypoint.sh`, so backend, artifact store, allowed hosts and workers can be set with environment variables (`MLFLOW_BACKEND_STORE_URI`, `MLFLOW_ARTIFACTS_DESTINATION`, `MLFLOW_ALLOWED_HOSTS`, `MLFLOW_WORKERS`). Defaults are the temporary setup in section 1.
- **Elastic Beanstalk:** MLflow 3.x answers unknown Host names with HTTP 403, so the deployment sets `MLFLOW_ALLOWED_HOSTS`. See `docs/mlflow_deploy.md`.

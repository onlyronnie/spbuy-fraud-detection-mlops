# PBI-14 — Shared MLflow and registry access test

Owner: **Titus** · Issue: #14 (PBI-14) · Depends on: PBI-13
Status: **Test passed on two computers, 2026-11-24.** Run and registry references below are disposable (see section 5).

> This is an **infrastructure test with a dummy model**. It is not anyone's graded V1 (PBI-19/20).

## 1. What was tested

`deploy/mlflow/access_test.py` (two modes) against the shared server `http://spbuy-mlflow-env-1.eba-qfme5d22.us-east-1.elasticbeanstalk.com` (MLflow 3.18.0, see `docs/mlflow_deploy.md`).

| Mode | Where | What it does |
| --- | --- | --- |
| `log` | Computer A: Titus's laptop | Logs a run with 3 params, 1 metric and a model file; registers the model as a new version; sets the alias `test-champion`; reloads the model from the registry and checks its predictions |
| `read` | Computer B: Veron's laptop | Finds the run by its ID, checks params, metric and tag, downloads the model, and loads it three ways (by run, by version number, by alias), comparing predictions with the expected values |

## 2. References (disposable)

| Item | Value |
| --- | --- |
| Experiment | `pbi14-access-test` |
| Run name / ID | `pbi14-<user>@<computer name>` (written from Titus's laptop) / `1273290f07a04902883e5b1668f03a2f` |
| Tags | `purpose=infrastructure-test`, `pbi=PBI-14`, `written_by=<user>@<computer name>` (Titus's laptop) |
| Params / metric | `model_type=logistic_regression`, `seed=42`, `n_features=2` / `train_accuracy=0.94` |
| Registered model | `infra-test-dummy`, **version 1** (`models:/infra-test-dummy/1`) |
| Alias | `test-champion` (`models:/infra-test-dummy@test-champion`) |

**How this is kept apart from graded V1 work:** its own experiment name, its own registered-model name, and a tag on every run. The graded V1 runs and registry entries (PBI-20/22) must use other names. The registry naming scheme for them is still open and is for PBI-22 to approve.

## 3. Results

| # | Check | Computer A (write) | Computer B (read) |
| --- | --- | --- | --- |
| 1 | Run has params, metric and model file | OK | — |
| 2 | Run found by its ID | — | OK (status FINISHED) |
| 3 | Params match | — | OK |
| 4 | Metric present | — | OK (`train_accuracy=0.94`) |
| 5 | Tagged as infrastructure test | — | OK |
| 6 | Model file downloadable from the run | — | OK |
| 7 | Model loads from the run and predicts correctly | — | OK |
| 8 | Registry version 1 loads and predicts correctly | OK | OK |
| 9 | Registry version points at that run | — | OK |
| 10 | Alias `test-champion` loads and predicts correctly | OK | OK |

Computer A: 3/3 checks, `RESULT: PASS` (2026-11-24, shortly after the environment was rebuilt, before Computer B ran). Computer B: 9/9 checks, `RESULT: PASS` (2026-11-24 14:12, reported by Veron).

![Veron's read test](images/mlflow_access_read_veron.jpg)

Computer B used MLflow 3.18.0 (the same version as the server) with only the server URL: no AWS keys or S3 access.

## 4. Access problems found (to know before PBI-20)

1. **The server was unreachable after the Learner Lab session ended.** Veron's first attempt (against an older run ID) hung. When a lab session ends, Auto Scaling replaces the instance and the app is not redeployed, so the environment looks Green while nothing answers. Fix: start the lab, then Actions → **Rebuild environment** (about 5 minutes). Details: `docs/mlflow_deploy.md`.
2. **A rebuild empties MLflow**, so every run ID, registered version and alias vanishes (storage is still temporary until PBI-16/17). The first run ID (`b134933c…`) was lost this way and the test was repeated with a new one. **Do not log graded V1 runs until PBI-16/17 are done.**
3. **The client must be MLflow 3.18.0** to match the server.
4. **MLflow 3.x stores a logged model as its own entry**, not in the run's artifact list. The test script was fixed to check the model file through the run's model URI.
5. **On a default Windows console MLflow's emoji output crashes a script** after the run is logged. `access_test.py` switches to UTF-8; for other scripts set `PYTHONUTF8=1`.
6. **The server has no login and no HTTPS** (`docs/mlflow_architecture.md` §6).
7. **Script updated after the result above (PBI-17).** Veron's run used the first version of `access_test.py`. On S3 storage the `runs:/<id>/model` route looked in a run folder that does not exist (MLflow 3.x keeps models as their own entries) and the server answered 500 with long retries, so the test appeared to hang. Checks 1 and 7 now go through the run's logged-model ID (`models:/<model id>`) instead, and pass on both local-disk and S3 storage. The other checks are unchanged.

## 5. Scope and what is still open

- Tested from **two computers** (Titus and Veron). Elan's and Shajesh's laptops have not run it. Each can run the `read` command above, replacing the run ID with a current one from a fresh `log` run.
- The run and registry entries listed here exist only while this server is not rebuilt.
- Next: PBI-15 (decision, PR #344), then PBI-16 and PBI-17 so that runs, registry entries and model files survive a rebuild. Then the graded V1 logging (PBI-20).

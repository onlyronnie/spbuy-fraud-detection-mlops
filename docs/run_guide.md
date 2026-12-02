# Deployment and run guide (PBI-46)

Owner: **Titus** (T01–T03, #308–#310). Teammate test: **Elan** (T04, #311). Parent: #77.
Status: **Walkthrough complete (section 9).** Cloud checks on 29 Nov 2026 and the live RDS practice load and rerun on Elan's laptop on 30 Nov 2026.

> No passwords or keys are written in this guide. `<…>` marks a value you fill in. Ask Elan for the RDS
> password privately (never in GitHub or a shared chat). `.env` is never committed.

What this guide covers: set up your laptop, check the connection, run a batch from three URLs, find logs and
evidence, read the model registry, restore after a failure, and back up MLflow. Commands are PowerShell, run from
the repository root. On Linux or macOS, activate the virtual environment with
`source .venv/bin/activate` and copy the settings file with `cp .env.example .env`.

## 1. Set up a laptop

You need Git and **Python 3.13** (the version Veron's runs and the evaluation evidence used). Use the same
version as everyone else: MLflow warns that a model saved on 3.14 may not load cleanly on 3.13 (the V1/V2 models
saved on 3.14 did load on 3.13 in the teammate retrieval checks, so this is a warning, not a failure). The team still
has to confirm this one version, so if it picks another, change it here and in the README.

```powershell
git clone https://github.com/onlyronnie/ST1519-CA1-SPBuy.git
cd ST1519-CA1-SPBuy
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

`requirements.txt` holds everything the pipeline and the Prefect analytics need. The extra files
(`requirements-etl.txt`, `-models.txt`, `-notebooks.txt`, `-runner.txt`, `-tracking.txt`,
`-rds-performance.txt`) are the narrower sets used by single components and are not needed for this guide.
`mlflow` is pinned to **3.18.0** to match the server (a newer client can fail against it).

## 2. External settings (`.env`)

All settings come from environment variables or a local `.env` file (`src/config.py`). A real environment
variable wins over `.env`. Create yours from the template, then fill in the RDS host, username and password. Use the table to check the other settings.

```powershell
Copy-Item .env.example .env
notepad .env
```

| Variable | Needed for | Value |
| --- | --- | --- |
| `RDS_HOST` | everything that reads or writes the database | RDS endpoint, `almlopca1.cx02ss6okje3.us-east-1.rds.amazonaws.com` |
| `RDS_PORT` | same | `3306` |
| `RDS_USER` | same | database user (ask Elan) |
| `RDS_PASSWORD` | same | **ask Elan privately; never commit or paste it** |
| `RDS_DB` | same | `spbuy` (the real data). For a practice load, override this with the name of your own practice copy (section 5) |
| `MLFLOW_TRACKING_URI` | training, logging, retrieval | `http://spbuy-mlflow-env-1.eba-qfme5d22.us-east-1.elasticbeanstalk.com` (no `:5000`) |
| `MLFLOW_ARTIFACT_LOCATION` | optional | leave blank: the server stores artifacts in S3 itself |

`.env` is in `.gitignore`. Check `git status` shows no `.env` before every commit.

## 3. Check the connection

```powershell
python -m src.db.connection
```

Expected: `Read OK: MySQL 8.4.11, schema spbuy, user <user>@%` then `Rollback OK: inserted row was undone`
(the test row is rolled back, nothing is kept). A timeout means the RDS is off or your network blocks port 3306
(section 7). Check the MLflow server:

```powershell
Invoke-WebRequest "http://spbuy-mlflow-env-1.eba-qfme5d22.us-east-1.elasticbeanstalk.com/health"
```

Expected: `OK`, HTTP 200. If it does not answer, see section 7 (Learner Lab restart).

## 4. Repository layout

| Path | What is in it |
| --- | --- |
| `sql/schema.sql` | RDS schema (safe to rerun, never drops data) |
| `src/config.py`, `src/db/` | settings, connection, loader (`load.py`), practice copy (`practice_db.py`) |
| `src/data/` | quality analysis, validation, cleaning, joins |
| `src/etl/` | `cli.py`: the batch command (download and validate); incoming-batch cleaning and joins |
| `src/ml/` | features, splits, training contract, runner, MLflow logging (`tracking.py`), each student's models |
| `src/analytics/<student>/` | the three business-insight queries and the Prefect flow per student |
| `deploy/mlflow/` | Dockerfile, entrypoint, bundle builder and tests for the MLflow server on Elastic Beanstalk |
| `config/` | model task manifests and the evaluation config |
| `scripts/` | one-off training, diagnostics and evidence scripts |
| `tests/` | unit tests and the practice batches (`tests/fixtures/batches/`) |
| `docs/` | one write-up per PBI with its evidence (`docs/evidence/` holds screenshots) |
| `data/` | local data: `raw/` (base CSVs), `incoming/` (downloaded batches), `processed/` (cleaning logs). Git-ignored |
| `outputs/` | charts and per-run Prefect folders. Git-ignored |

## 5. MySQL schema and customer snapshots

Database `spbuy` on the team RDS (MySQL 8.4.11). Full detail: [database_schema.md](database_schema.md).

| Table | Key | Holds |
| --- | --- | --- |
| `batch_runs` | `batch_id` | one row per load: source, status (`started`, `loaded`, `failed`), times, row counts |
| `customers` | `country_code + customer_id` | identity and first batch |
| `customer_snapshots` | `country_code + customer_id + batch_id` | customer values as they were in that batch |
| `orders` | `country_code + order_id` | cleaned orders with `flag_*` columns |
| `labels` | `country_code + order_id` | `is_fraud` and the snapshot the label was linked to |
| `labelled_orders` (view) | | orders + labels + linked snapshot; use it for analysis and training |

**Snapshots.** Each batch adds a snapshot row for every customer in it. A label is linked to the customer's
latest snapshot **at load time** and is never relinked, so old orders keep the customer values they were
loaded with. A snapshot records what the file contained, not proof of what was known when the order was placed.

**Reruns.** Loading the same batch again inserts nothing and skips every row (duplicate protection).

**Practice copies.** Never load practice data into `spbuy`. `python -m src.db.practice_db create --target <name>`
copies `spbuy` into a practice database inside the RDS (it refuses any target not named `spbuy_*`, and never writes
to `spbuy`). Use `RDS_DB=<name>` in your terminal for practice loads and `python -m src.db.practice_db status --target <name>`
to compare it with `spbuy`.

- **Independent runs: use your own copy**, for example `spbuy_test_<yourname>`. Creating it is safe to repeat only
  with `create` (it stops if the copy already exists). Nobody else's data is touched.
- **`spbuy_test` is shared** (the Prefect freshness checks and teammates' rehearsals use it). **`create --replace`
  on it drops the whole database** and rebuilds it, so run that only when the owner (Titus) has told the team.
  Without `--target`, every command defaults to `spbuy_test`.
- **Check which database a terminal points at** before any write:

```powershell
python -c "from src.db.connection import get_engine; print(get_engine().connect().exec_driver_sql('SELECT DATABASE()').scalar())"
```

## 6. Run a batch from three URLs

### 6.1 Practice run (permitted data)

The synthetic practice batches are public at
`https://raw.githubusercontent.com/onlyronnie/spbuy-practice-batches/main/` (see [practice_data.md](practice_data.md)).
Use **your own practice copy** of the database (section 5). Create it once (takes about a minute; it stops with a
message if it already exists), point this terminal at it, and check the name:

```powershell
python -m src.db.practice_db create --target spbuy_test_<yourname>
$env:RDS_DB = "spbuy_test_<yourname>"
python -c "from src.db.connection import get_engine; print(get_engine().connect().exec_driver_sql('SELECT DATABASE()').scalar())"
```

The last command must print `spbuy_test_<yourname>`. Then run the batch:

```powershell
$base = "https://raw.githubusercontent.com/onlyronnie/spbuy-practice-batches/main"
python -m src.etl.cli --customers-url "$base/customers_practice_valid.csv" `
  --orders-url "$base/orders_practice_valid.csv" `
  --labels-url "$base/labels_practice_valid.csv"
```

Expected (checked 2026-11-28): three `Downloaded … rows` lines (190 / 200 / 200 rows), then
`Validation PASS_WITH_FLAGS | 0 fatal, 0 reject_rows, 2 flag, 75 pass` and
`VALIDATED batch_id=practice_valid execution_id=<id> validation=pass_with_flags rows_to_reject=0 folder=data\incoming\<id>`.
The line `Nothing was written to RDS` is correct: this command only downloads and validates.

Then clean and load that folder (copy the `<id>` from the output):

```powershell
python -m src.db.load --incoming --data-dir data/incoming/<id> --batch-id practice_valid
```

Expected, **in your own fresh copy**: `Load counts … orders: inserted 200`,
`RDS counts: {… 'labelled_orders': 200, 'fraud_orders': 20, 'status': 'loaded'}`. Run it again: every count shows
`inserted 0 … skipped`. **If the batch is already in the database** (for example the shared `spbuy_test`, where
`practice_valid` was loaded on 28 Nov), the first run already shows `inserted 0 … skipped 200` and the same
`RDS counts`; that is the duplicate protection working, not a failure. Check with
`python -m src.db.practice_db status --target spbuy_test_<yourname>`: `spbuy` unchanged and your copy shows
`practice_valid: loaded, 200 orders`.

Other batches (`practice_dirty`, `practice_invalid_rows`, `practice_perf` and so on) are listed in
[practice_data.md](practice_data.md). **Tutor URLs are for the interview only.** Never use them
in a rehearsal. For the real interview batch, tell the team first, then make sure the terminal points at `spbuy`:
`Remove-Item Env:RDS_DB` only removes the terminal's override, so the database falls back to the `RDS_DB` line in
`.env`, which may still say a practice copy. Run the `SELECT DATABASE()` check from section 5 and continue only if it
prints `spbuy`.

**Full ETL on main.** The walkthrough above exercises download, validation and
load. For the integrated pipeline, install `requirements-etl.txt` in the
project environment. Set the private RDS settings and `MLFLOW_TRACKING_URI`
using [section 2](#2-external-settings-env). Set `RDS_DB` in the same terminal to your
authorized isolated practice schema, verify the connected schema and local
`labelled_orders` view as shown in the [rehearsal runbook](etl_orchestration.md).
Use the approved evaluation config and frozen reference directory.

```powershell
$base = 'https://raw.githubusercontent.com/onlyronnie/spbuy-practice-batches/59109f0ee81f4d9b531797857164827598bcd1fd'
$evaluationConfig = '<approved evaluation config JSON>'
$referenceDir = '<approved frozen reference directory>'
python -m src.etl.main --batch-id practice_perf --customers-url "$base/customers_practice_perf.csv" --orders-url "$base/orders_practice_perf.csv" --labels-url "$base/labels_practice_perf.csv" --manifest config/model_tasks.yaml --evaluation-config $evaluationConfig --reference-dir $referenceDir --practice-schema $env:RDS_DB --rds-read-profile standard --output-root artifacts/etl/rehearsal
```

The schema guard checks the isolated target before loading. The run writes its
summary, stage and model receipts under `artifacts/etl/rehearsal/<execution-id>/`.
For a committed batch with failed post-load work, reconcile its receipt and
use the [guarded recovery procedure](training_timing.md#recover-the-ordered-rehearsal-from-saved-fits).
The example above uses the standard reader. The
[successful eight-model rehearsal](evidence/fresh_three_worker_rehearsal.json),
execution `20261129T141220Z-5b085e5b`, used
`--rds-read-profile compressed` and took 386.866 seconds through verified
artifacts. The 180-second requirement remains open.

### 6.2 Where logs and results appear

| What | Where |
| --- | --- |
| Download and validation log | terminal output; files in `data/incoming/<execution-id>/` incl. `validation_report.csv` |
| Cleaning counts and rules | terminal output and `data/processed/batches/<batch-id>/` |
| Load result and state | terminal (`RDS counts`, `Batch state`) and the `batch_runs` table |
| Model runs and metrics | MLflow UI (experiment `spbuy-etl-models`; demos use `spbuy-etl-integration-tests`) |
| Prefect analytics | Prefect UI (logs, Artifacts tab) and `outputs/<student>/runs/<timestamp>_<run name>/` |
| Evidence for each PBI | `docs/<topic>.md` and `docs/evidence/` |

## 7. Recovery

| Problem | What to do |
| --- | --- |
| **Learner Lab session ended** (about 4 h). The MLflow URL stops answering although Elastic Beanstalk says Green | Start the lab, open Elastic Beanstalk, environment `Spbuy-mlflow-env-1`, Actions → **Rebuild environment** (about 5 minutes). Runs and the registry live in RDS and the files in S3, so nothing is lost. Check `/health` before using it. Details: [mlflow_deploy.md](mlflow_deploy.md). |
| MLflow UI loads but shows "You do not have permission" or empty lists | The CORS property is missing or wrong: [mlflow_deploy.md](mlflow_deploy.md) §5a. |
| MLflow starts then stops answering | Job execution must stay off (`MLFLOW_SERVER_ENABLE_JOB_EXECUTION=false`) and the instance must be t3.medium or larger: [mlflow_deploy.md](mlflow_deploy.md) §5. |
| `python -m src.db.connection` times out | The RDS is in Elan's lab, which must be started and the RDS running; check `RDS_HOST`/`RDS_PORT` and that your network allows port 3306. Elan restarts it; MLflow needs RDS running before the app starts. |
| A batch stops with an error | Read the last log line. A validation failure stops **before any RDS write**; fix or replace the file and run the same commands again. A load interrupted midway can be rerun: rows already loaded are skipped. Failed attempts show in `batch_runs` (status `failed`). |
| A Prefect run fails | The error is in the run's logs. Fix the cause (usually the connection) and trigger again; nothing is half-saved because every run has its own output folder. |

## 8. Champion pointer, branches and backup

### 8.1 Models, registry and the champion pointer

Every training run is a run in the MLflow server (experiment `spbuy-etl-models`), tagged with batch and
execution IDs; filter with `tags.etl_run_id`. A **champion** is a registered-model **alias**. To find it: MLflow UI →
Models → the registered model → the version carrying the alias, or in Python
`MlflowClient().get_model_version_by_alias("<model name>", "<alias>")`. Load with `models:/<name>@<alias>`
(the run artifact path can hang with the S3 setup). Check the
[current champion in the registry record](model_registry.md#current-champion)
before retrieving it. The `test-champion` alias on `infra-test-dummy` is for
infrastructure checks.

### 8.2 Branches and pull requests

One branch per PBI, named `feat/pbi<NN>-<owner>-<topic>`, cut from `main`. Commit messages end with the task issue
numbers. Open a PR titled `PBI-<NN> | <Owner> | <title>` whose body starts with `Closes #<task issues>`, states what
was added, the results, and the cautions. A teammate who did not write the code reviews it; fix every
"Changes requested" before merging. PRs that depend on another PR are stacked: merge the lower one first.
Never commit `.env`, data CSVs, `outputs/` or screenshots that show the RDS password.

### 8.3 Backup and restore of MLflow (metadata DB **plus** artifacts)

MLflow state is two stores that must be backed up **together** (a database copy without its files, or the
reverse, leaves runs pointing at missing models):

| Store | Where | Backup |
| --- | --- | --- |
| Run and registry metadata | RDS schema `mlflow` (Elan's lab) | `mysqldump` of schema `mlflow` (`--single-transaction`) |
| Model files | S3 `spbuy-mlflow-artifacts-ca1-6f2a`, prefix `artifacts/` (Titus's lab) | copy the prefix: `aws s3 sync s3://spbuy-mlflow-artifacts-ca1-6f2a/artifacts <folder>` |

Take both in the same minute, record `sha256` of each file, and keep them outside both Learner Lab accounts.

**Isolated restore test.** Start a *second* MLflow server (same version 3.18.0) that sees only the restored copies
(a scratch MySQL schema and a local artifact folder), never the live database, and check that an old run ID is found
with its parameters, metrics and loadable model. The Learner Lab test of this kind was done on 2026-11-24 for the
earlier SQLite setup and passed (run, parameters, metric, tag, registry entry and model file all found) ([mlflow_metadata_migration.md](mlflow_metadata_migration.md) §3, from the MLflow PRs #342–#349: merge them first).
**The MySQL + S3 version of the procedure above has not been run yet**; do it once and record the result here.

**Old run IDs after a migration.** Runs keep their IDs because the metadata is copied, not recreated. If a migration
fails, point `MLFLOW_BACKEND_STORE_URI` and `MLFLOW_ARTIFACTS_DESTINATION` back at the original stores (the previous
values are noted before every change) or start the restored original service, and the same run IDs resolve there.

### 8.4 Deploy or redeploy the MLflow server

Build the source bundle with `python deploy/mlflow/make_eb_bundle.py` (three files only: no secrets), upload
`deploy/mlflow/dist/spbuy-mlflow-eb.zip` as a new application version in Elastic Beanstalk, and set the environment
properties listed in [mlflow_deploy.md](mlflow_deploy.md) §3. The URL is shown at the top of the environment page.
Never deploy again while the environment says "updating". Evidence: [mlflow_deploy.md](mlflow_deploy.md) §4.
Persistence and S3 setup: [mlflow_setup.md](mlflow_setup.md).

## 9. Teammate test checklist (T04, Elan)

Start from a clean checkout on your own laptop, follow only this guide, and record every step that was missing,
unclear or wrong (fix it in this file in the same PR). The checks below were run from a clean cloud checkout of `e23f74e` on 29 Nov 2026.

| # | Step | Expected | Result / notes |
| --- | --- | --- | --- |
| 1 | Section 1 set-up | `pip install` finishes without errors | Installed `requirements.txt` into Python 3.13.5. The cloud image lacked `ensurepip`, so pip from an existing environment installed into the new virtual environment. |
| 2 | Section 2 `.env` | file created, not in `git status` | Template copied and ignored. RDS credentials were unavailable in the cloud session. |
| 3 | Section 3 connection | `Read OK` and `Rollback OK`; MLflow `/health` is `OK` | MLflow health returned `OK`. Laptop, 30 Nov: `Read OK: MySQL 8.4.11, schema spbuy` and `Rollback OK: inserted row was undone`. |
| 4 | Section 6.1 download and validate | `VALIDATED … rows_to_reject=0` | Downloaded 190 customers, 200 orders and 200 labels. `PASS_WITH_FLAGS`, with 0 fatal, 0 rejected and 2 flagged checks. |
| 5 | Section 6.1 create your own copy, `SELECT DATABASE()` check, then load | the check prints your copy name; `inserted 200`, state `loaded`; second run `inserted 0` | Laptop, 30 Nov, copy `spbuy_test_elan`: cleaning kept 190 customers, 200 orders and 200 labels with 0 rejected. First load: 190 snapshots, 200 orders, 200 labels, 20 fraud, `status: loaded`. Second load: 0 new customers, counts unchanged at 190/200/200, so a rerun does not duplicate data. |
| 6 | `python -m src.db.practice_db status --target spbuy_test_<yourname>` | `spbuy` unchanged | After the practice load, the team schema `spbuy` still had 949,889 orders (the same count recorded before the practice load). |
| 7 | Find the log and validation files (6.2) | files exist where listed | Validation CSV and status JSON found in the folder printed by the CLI. |

**Problems found on the laptop run (30 Nov 2026) and fixed in this PR:**
- The quick start set `$batchFolder` to `REPLACE_WITH_EXECUTION_ID` without saying where the ID comes from. Leaving it
  unset gave `error: argument --data-dir: expected one argument`. The README now says to paste the `execution_id`
  from the `VALIDATED` line, with an example.
- `$env:RDS_DB` only lasts for the current terminal. If a new terminal is opened, set it again before loading, or the
  load goes to `spbuy`. The README now says this next to the load command.

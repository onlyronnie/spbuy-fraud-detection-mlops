# ETL orchestration and post-commit failure evidence

Owner Shajesh; #85/#86/#87/#88 under #50; retraining guard #228 under #47.
Prepared 25 November 2026. This integration is a **draft**, not a successful
live ETL rehearsal or a claim that all eight required models exist.

## Delivered boundaries

`src/etl/main.py` runs download → validate → clean → join → transactional load
→ cumulative fetch → manifest training → per-successful-model logging. It reuses
the existing component functions; no cleaning or training algorithm is copied.
Fatal data/load/cumulative failures skip later work. If one trained model fails,
successful independent models still reach logging. A logging outage does not
undo committed data; the overall result fails and retains model-success versus
logging-success separately. Post-load status recording is attempted separately.

Every stage gets elapsed seconds, status and a private JSON record. A per-batch
log and incrementally saved summary retain execution/batch identity, sanitised
source URL provenance, RDS counts, model outcomes and returned MLflow run IDs.
URL query strings are omitted from the summary and the full URL is fingerprinted.
Raw exceptions are not published. Failure status agrees across summary, stage
JSON and log. Existing execution directories are not overwritten.

`data_committed` is false before load, true after a confirmed committed receipt,
and null/unknown if load was attempted but its commit could not be confirmed.
A disconnect after commit must not be misreported as rollback. Check the batch's
actual state before retrying an unknown outcome. No automatic destructive reset
or rollback of an already committed batch is attempted.

`src/etl/retrain.py` independently checks validation/clean/join/load success and
the current batch's committed receipt before invoking either request preparation
or the runner. Every unattempted manifest task is reported on a failed gate.
`src/ml/cumulative_partitions.py` resolves the accepted PBI-18 frozen customer membership,
hash-checks train/selection reference files, preserves exact frozen selection
rows and excludes every non-training customer group, including later orders
from held-out customers. It never opens the final-test reference. Missing frozen
identities or tampered reference files stop preparation. It retains cumulative
dataset identity and the evaluation reference in the shared request.

The adapter verifies a private, hash-pinned frozen base customer membership
export before download/load. Incoming customers absent from this list all enter
training; later orders of frozen held-out customers remain excluded. It does not
reapply the original split hash to incoming groups. The final-test data/reference
file remains unopened at runtime; the membership export contains identities and
split only, with no labels or features.

A validation use is a champion-selection round, not each automated retrain or
logging retry. Missing/invalid actual round history, fifth-round reuse, drift or
schema review flags set promotion_allowed=false in the report and MLflow tags.
They do not stop valid automatic retraining/logging or invent/reset a counter.
Invalid approved membership or training inputs still stop fitting. Baseline
statistics remain training-only; new-batch-specific drift evidence and the actual
promotion review/history still need verification. This PR never promotes a model.

## Actual integration versus test doubles

The preparation tests use the PBI-27/28/29/30 implementations integrated from
main. A localhost HTTP server exposes the repository practice fixtures. Both the
valid and dirty batches produce 200 labelled orders. The missing-column batch
stops at validation and reports the missing `payment_method` and `is_fraud`
columns in stdout, the stage JSON and the run log. No tutor data is used.

The orchestration tests use synthetic DB and logging receipts. One test runs
the actual shared manifest runner with its three demo tasks and deliberately
fails the middle task. The final task still runs and its logging receipt is
retained. The full command returns nonzero on required failures or an unfinished
post-load record. These checks cover control flow. Live rollback, data and model
persistence, and rehearsal timings remain pending.

The cumulative membership resolver was additionally checked on all 949,872
permitted joined base rows: 665,486 training / 142,034 unchanged selection;
284,386 rows excluded from fitting. Source hashes match before/after. The final
reference file was never opened and no model fitted. Training-only fraud/category
baseline statistics are recorded in docs/evidence/base_partition_verification.json.
They do not establish the team's actual validation-reuse count.

Observed local full-base source read/clean: 38.477849 s; join: 12.240501 s;
partition resolution: 15.838625 s. These are component observations on historical
base input, not a repeated complete new-batch ETL benchmark or a guarantee of
future timings. Do not add them to model times from different runs and present
the sum as a measured end-to-end run. Remaining models/logging/RDS stages still
need actual measurement and a team-agreed contingency allowance.

## Commands and remaining adapters

From the checkout root, install the declared ETL dependencies and run:

```powershell
python -m pip install -r requirements-etl.txt
python -m unittest discover -s tests -p test_etl_orchestration.py -v
python -m unittest discover -s tests -p test_etl_preparation_integration.py -v
python -m unittest discover -s tests -p test_cumulative_partitions.py -v
python -m src.etl.main --customers-url <permitted-url> --orders-url <permitted-url> --labels-url <permitted-url> --batch-id <practice-id> --prepare-only
```

Preparation returns status **prepared**, not full ETL success; load/fetch/train/log
are explicitly skipped. It does not require credentials or write to RDS/MLflow.

The checkout includes the merged preparation and training-contract modules.
The integration test runs the CLI with `PYTHONPATH` unset. Explicit preparation
exits 0 and reports `prepared`. Required full-run failures and incomplete
post-load recording exit nonzero.

The orchestration uses the post-load `pending`, `done` and `failed` states
covered by #371. #367 covers download and validation through the earlier
`src.etl.cli` entry point. #371 depends on #367 and covers live recovery in a
throwaway schema. Both retain their separate reviews. Their shared-schema
recovery tests are outside this verification run.

Reproduce offline base membership and source before/after hashes with no fit:

```powershell
python -m scripts.verify_cumulative_membership --data-dir <permitted-base-dir> --reference-dir <accepted-refs> --evaluation-config <accepted-config.json> --output artifacts/new-base-membership.json
```

Full mode additionally requires the model manifest from #360, cumulative reader
#353, transactional loader #356, evaluation config/references #350 and review of
the included partition/logging adapters. The CLI defaults to these implementations
and permits reviewed replacements through arguments, without source edits:

- `--partition-entrypoint src.ml.cumulative_partitions:prepare_request`: `prepare_request(cumulative_tuple, config,
  reference_dir, artifact_dir) -> TrainingRequest`. It must implement the frozen
  partition/reuse policy described above. Implementation is included here; live
  reuse-ledger provenance and complete model execution are not established.
- `--logging-entrypoint src.ml.tracking:log_model`: `log_model(result, context) -> dict`
  with status=success, original run_id and model_uri after verified upload/readback.
  Context includes batch_id, execution_id, task_id, training seconds and evaluation
  reference/version. Titus owns #48; this is a shared contribution for his review.

`--evaluation-config` and `--reference-dir` are required in full mode. Missing components or invalid approved membership fail setup before downloading
or loading. Unknown/expired selection history pauses promotion, not training.
Baseline drift is recorded against actual cumulative training data.
The shared connection helper reads only environment/ignored .env settings.
Live ETL/practice loading is deliberately not executed while dependencies are
incomplete. No full-flow <=180-second claim, registry change, teammate approval,
task completion or parent fulfilment is asserted.

## Shared service follow-up

The included MLflow adapter passed live synthetic logging/filtering/hash/load/
clean-process prediction and serial-retry checks on the existing team service;
see docs/etl_tracking.md. This is not a complete real-model ETL run.

Actual analytics RDS read/check/version and frozen-partition resolution now pass
on the loaded base batch: 949,872 cumulative rows, 665,486 training, 142,034 frozen
selection, 284,386 excluded from fitting. The final-test reference stayed closed
and no real model was fitted. The fetch/check/partition observation took 74.440234 s.
See docs/evidence/rds_cumulative_verification.json. This clears the missing actual
read-path evidence; multi-batch loading/recovery and all-model execution still need
verification, and the real reuse ledger has not been invented.

PR #362 adds an optional native/compressed connection profile. After its review/
integration and optional requirements installation, select
`--rds-read-profile compressed` for the cumulative read. The transaction loader
keeps its existing engine; the new read engine is separate and disposed afterwards.
The selected profile is retained in the cumulative-stage report. Initial compressed
read was 25.7 s; repeated helper reads were 55.6/69.7 s, so the fastest sample must
not become a promised budget. No SQL/index/schema change was adopted. Complete
manifest timing plus the actual contingency allowance remains unresolved.

Earlier validation: **169 non-RDS/local regression tests passed** (11 live database
cases excluded), including 8 logger tests, 7 cumulative tests and the promotion
gate propagation test.
The service evidence is read-only except explicitly labelled MLflow infrastructure
runs; analytics records, registry entries and AWS infrastructure are unchanged.

## Veron review follow-up (25 November)

The #350 comment 7160352997 exposed two issues corrected here: incoming customers
were being rehashed and dropped from fitting, and selection review triggers were
being treated as retraining blockers. Seven cumulative tests now cover all-new
customers, unchanged frozen exclusions, tampering/missing identities, preflight,
promotion-only pauses and separate cumulative transport. A nullable pandas
comparison initially missed an absent reference key; fillna(False) now rejects it,
and the existing missing-identity regression passes.

Fresh full-base membership checks preserve all 949,872 rows and the original
665,486/142,034 train/selection counts, with source hashes unchanged. See
docs/evidence/base_partition_after_review.json. No model was fitted. All 169
non-RDS/local cases passed after running with localhost sockets permitted; the
sandbox attempt failed with WinError 10013 (17 failures/3 errors). All 11 live
RDS cases were excluded. Eight shared logger tests now include distinct reference
versus training versions, promotion gate metadata and Veron's result.details.
The HTTP Origin fix passed six read-only checks; this is not visual UI or rebuild
evidence. No registry/promotion or analytics database writes occurred.

## 27 November verification for #85, #88 and #228

Shajesh verified code commit `7d59ba53b8b1852b99bc023442c036810d8882af`
with fetched main `e2816a19bedbcd1157b80ddc283d238ff60321ee` merged. The
environment was Windows PowerShell with Python 3.13.3 in an isolated virtual
environment. Startup with system Python failed because pandas was absent.
The declared ETL requirements installed successfully in the virtual environment.

A Git export of the old PR head `e4327e8` reproduced exit 2,
`ETL_SETUP_FAILED / ModuleNotFoundError`. Calling `build_services` in that
export identified the missing module as `src.etl.clean_incoming`. A clean Git
export of the code commit passed the preparation command without `PYTHONPATH`.

| Repository fixture | Exit | Status | Joined labelled orders | Data committed |
| --- | --- | --- | --- | --- |
| `practice_valid` | 0 | `prepared` | 200 | false |
| `practice_dirty` | 0 | `prepared` | 200 | false |
| `practice_missing_column` | 1 | `failure` | skipped | false |

For the rejected fixture, stdout, `validate.json` and the batch log agree on
`VALIDATE_FAILED`. The reason identifies missing `orders.payment_method` and
`labels.is_fraud`. Every stage after validation is skipped.

The localhost server served only `tests/fixtures/batches`. The command used
the following arguments for each batch, with the server's assigned loopback port.

```powershell
.venv/Scripts/python.exe -m src.etl.main --batch-id $batch --prepare-only --customers-url "http://127.0.0.1:$port/customers_$batch.csv" --orders-url "http://127.0.0.1:$port/orders_$batch.csv" --labels-url "http://127.0.0.1:$port/labels_$batch.csv"
```

The focused test command ran **72 tests in 14.748 seconds**, all passing.

```powershell
python -m venv .venv
.venv/Scripts/python.exe -m pip install -r requirements-etl.txt
Remove-Item Env:PYTHONPATH -ErrorAction SilentlyContinue
.venv/Scripts/python.exe -m unittest tests.test_etl_cli tests.test_etl_preparation_integration tests.test_etl_orchestration tests.test_validate tests.test_model_runner tests.test_cumulative_partitions -v
git diff --check
```

The broad local run reported `Excluded 18 live RDS tests`,
`Ran 261 tests in 55.294s`, and `OK`. The excluded classes include both loader
suites that create and tear down schemas. The command below supplies the same
test selection to the virtual environment interpreter.

```powershell
$env:PYTHONIOENCODING = 'utf-8'
@'
import unittest

def cases(suite):
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            yield from cases(item)
        else:
            yield item

excluded = {'test_load.LoaderTests', 'test_loader.NewBatchLoaderTests', 'test_db_connection.LiveRdsTests'}
suite = unittest.defaultTestLoader.discover('tests')
local = []
skipped = 0
for test in cases(suite):
    if test.id().rsplit('.', 1)[0] in excluded:
        skipped += 1
    else:
        local.append(test)
print(f'Excluded {skipped} live RDS tests', flush=True)
result = unittest.TextTestRunner(verbosity=1).run(unittest.TestSuite(local))
raise SystemExit(not result.wasSuccessful())
'@ | .venv/Scripts/python.exe -
```

The command-level failure tests cover the retraining gate and independent model
continuation with synthetic receipts and demo models. The local verification
included no shared RDS writes, schema resets, live MLflow runs, registry or
champion changes, or AWS infrastructure changes. An approved writable practice
schema and the final eight-entry production manifest remain prerequisites for
the timed group rehearsal. The current manifest lists four V1 tasks. Elan's V1
and V2 code is on main and the production manifest still needs the approved V2
entry and the remaining contributors' reviewed entry points.

## Parallel ETL review dependency and practice rehearsal

This draft merges main at `2ccc912` and explicitly depends on the exact
#381 review head `f99d56fe8ba935e005dcde727b4a21a38803705e`. Review #381
independently before #361 sign-off. The download CLI retains main's
validation status and unique reject counting, and keeps response URLs and
raw HTTP reason text out of errors.

For full mode the CLI validates `SPBUY_MODEL_WORKERS` before downloading
or opening a database connection. Unset means one worker. The ETL process
loads once, confirms the transaction, fetches cumulative data once and
prepares the frozen training/selection request once. The runner receives
the validated worker count explicitly. Worker execution metadata and
sanitized failure codes are retained in the batch and model summaries.
The ETL parent logs successful independent results even when another
training task fails. The committed receipt and `pending` / `failed` /
`done` post-load status stay separate from the overall command result.
Re-execution uses the existing idempotent load and a new execution folder.

Local regression tests exercise the real ETL entry point and Windows
spawn worker runner on the authorized repository fixture. Their DB,
partition request and MLflow adapters are synthetic. A broken-pool
simulation drives a failed committed batch and an idempotent retry.
#381 separately exercises an actual worker exit. The frozen membership
tests use the real partition adapter. #367 local failure tests were included.
#371's live recovery tests and Veron's existing #361 load/rerun receipt
remain separate evidence. This run opened no live service connections.

### Clean-export verification

Exported code `ff6a4ec` to a clean directory and ran on Windows with Python
3.13.3 and `PYTHONPATH` unset. The localhost fixture server exposed only the
repository practice CSVs. `python -m src.etl.main ... --prepare-only` produced:

| Fixture | Exit | Result | Command-to-artifact wall |
| --- | ---: | --- | ---: |
| practice_valid | 0 | Prepared, 200 joined labelled rows | 1.611886 s |
| practice_missing_column | 1 | Validation failed, later stages skipped | 1.048962 s |

The focused command passed **81 tests in 39.312 s** from the same export:

```powershell
python -m unittest tests.test_etl_preparation_integration tests.test_etl_orchestration tests.test_etl_cli tests.test_etl_failures tests.test_cumulative_partitions tests.test_model_runner tests.test_model_runner_parallel tests.test_mlflow_tracking -q
git diff --check origin/main...HEAD
```

### Rehearsal prerequisites and command

- Candidate `8f7f149` includes the exact approved #381 and #388 heads.
- Use the eight mandatory slots in `config/model_tasks.yaml`. Elan #359/#369,
  Veron #364/#372, Titus #373/#375 and Shajesh V1 #365 are present on main.
  The candidate includes #388's threshold-preserving Titus V1/V2 artifacts.
  Shajesh V2 is unassigned pending #380
  and the official Shajesh V1 decision in #171. Record the agreed evaluation
  conditions before official selection. Preserve frozen membership, approved
  train/selection CSVs and original selection-use history.
- Get explicit authorization and writer credentials for a separate practice
  schema already populated with the approved base. Confirm the view joins and
  output columns against `sql/schema.sql` before the run. The practice flag
  verifies the connection's actual default database, the view definition's
  presence and its three local table dependencies before load. It records the
  definition hash. It also checks a separate cumulative read connection when
  configured. The account must be able to inspect the view metadata.
  [MySQL view dependencies](https://dev.mysql.com/doc/refman/8.0/en/information-schema-view-table-usage-table.html)
- Configure shared MLflow access and artifact verification for the approved
  rehearsal. The command below resumes the already loaded `practice_perf`
  batch with the same ID and byte-identical inputs. A separate fresh-batch
  timing needs fresh isolated state and team coordination.

From the checkout root, only after the prerequisites above are cleared,
install `requirements-etl.txt`, provide the approved service settings
(`RDS_HOST`, `RDS_PORT`, `RDS_USER`, `RDS_PASSWORD`, `MLFLOW_TRACKING_URI`)
through the existing private configuration, and run:

```powershell
$env:RDS_DB = 'spbuy_rehearsal_shajesh_20261128112838'
$env:SPBUY_MODEL_WORKERS = '4'
$base = 'https://raw.githubusercontent.com/onlyronnie/spbuy-practice-batches/59109f0ee81f4d9b531797857164827598bcd1fd'
$evaluationConfig = '<approved decision-backed evaluation config JSON>'
$referenceDir = '<directory with approved frozen references and customer membership>'
python -c "import os; from sqlalchemy import text; from src.db.connection import get_engine; from src.etl.main import _check_practice_target; e=get_engine(); print(_check_practice_target(e, os.environ['RDS_DB'])); c=e.connect(); print(c.execute(text('SELECT DATABASE()')).scalar_one()); print(c.execute(text('SHOW CREATE VIEW labelled_orders')).one()[1]); c.close(); e.dispose()"
# Compare the returned definition with sql/schema.sql before continuing.
$elapsed = [System.Diagnostics.Stopwatch]::StartNew()
python -m src.etl.main --batch-id practice_perf --customers-url "$base/customers_practice_perf.csv" --orders-url "$base/orders_practice_perf.csv" --labels-url "$base/labels_practice_perf.csv" --manifest config/model_tasks.yaml --evaluation-config $evaluationConfig --reference-dir $referenceDir --practice-schema $env:RDS_DB --rds-read-profile standard --output-root artifacts/etl/rehearsal
$etlExit = $LASTEXITCODE
$elapsed.Stop()
"ETL exit=$etlExit command-to-artifact seconds=$($elapsed.Elapsed.TotalSeconds)"
```

Retain the batch and per-model summaries, transaction receipt, verified
logging receipts and measured wall time. #381's benchmark was four
training-only refits with no CV. The complete eight-model workflow and
agreed contingency remain unmeasured for #227.

## Practice environment preflight — 28 November 2026

Checked draft #361 at `2f4460d`, main at `2ccc912`, #381 at `f99d56f`,
and #380 at `ad12c91`. #381 was open with no submitted approval. #380
was open with no submitted review. No #171 comment or #365 follow-up
recorded acceptance of `shajesh-tree-v1` as Shajesh's official V1.
The merged Titus source still serializes dictionaries at both versions.

The local ETL adapter setup accepted `SPBUY_MODEL_WORKERS=4` and all eight
mandatory slots with the approved frozen reference files. Worker fallback
was one. All seven named functions resolved without fitting. The local
training CSV, selection CSV and frozen customer export matched their
approved hashes. No final-test reference was opened.

| Required slot | Manifest entrypoint | Readiness in this checkout |
| --- | --- | --- |
| elan-v1 | `src.ml.models.elan_v1:train` | Importable and threshold-preserving fitted class in source. |
| elan-v2 | `src.ml.models.elan_v2:train` | Importable and reuses the same fitted class. |
| veron-v1 | `src.ml.models.veron_v1:train` | Importable with threshold-preserving fitted class. Corrected run from #364 remains the recorded artifact. |
| veron-v2 | `src.ml.models.veron_v2:train` | Importable and reuses the corrected fitted class. |
| titus-v1 | `src.ml.models.titus_v1:train` | Importable. Local fitted dictionary lacks runner-required `predict()`. |
| titus-v2 | `src.ml.models.titus_v2:train` | Importable. Same fitted artifact mismatch. |
| shajesh-v1 | `src.ml.models.shajesh_v1:train` | Importable with threshold-preserving fitted class. Official identity decision remains open. |
| shajesh-v2 | Unassigned | Mandatory slot. #380 remains unintegrated and official evaluation is gated. |

This table records source compatibility. No live original artifact was
retrieved in this check.

### Database availability and offline source evidence

No SPBuy connection settings were available from the process, Windows
user or machine environment, or an ignored project/worktree `.env`.
`src.config.load_settings()` stopped with missing `RDS_HOST`, `RDS_PORT`,
`RDS_USER`, `RDS_PASSWORD`, and `RDS_DB`. As a result, no database
connection, schema creation, copy, table or view inspection, or live
cumulative fetch occurred. Both existing shared schemas were left as-is.

The approved Downloads CSVs passed all three source-hash checks before
and after the real local clean/join and partition check. The approved
dataset identity is
`0403e312184d0caa4839e60c9d7481f30700811bc59ac8229d07606f04bad14e`.
The approved membership is
`4192f291d2d213034078a2bdc21af816647a039bec1fb1d4b1099668ba52c879`.
The local result is **949,872 joined, 665,486 training, 142,034 frozen
selection and 284,386 excluded from fitting**. Local wall time was
68.228 seconds, including hash checks, with 39.349 seconds for source
load/clean, 13.633 for join and 14.936 for partitioning.

From the ETL checkout in the existing Python 3.13.3 environment:

```powershell
$dataDir = Join-Path $env:USERPROFILE 'Downloads'
$referenceDir = '../shajesh-v2/data/processed/approved_reproduction_192'
python -m scripts.verify_cumulative_membership --data-dir $dataDir --reference-dir $referenceDir --evaluation-config config/model_evaluation.json --output artifacts/etl/practice-preflight-20261128/local-baseline-rerun.json
```

Expected live reconciliation for the base-only source comes from Veron's
existing #377 evidence and the previously verified #361 read:

| Item | Expected base count |
| --- | ---: |
| batch_runs | 1 |
| customers | 901,312 |
| customer_snapshots | 901,312 |
| orders | 949,889 |
| labels | 950,318 |
| labelled cumulative orders | 949,872 |

Expected live cumulative identity is `base_n949872_2d4cfc39f0d4`.
Verify the live source and isolated copy independently before relying on them.

### Read-only MLflow checks

The client was **3.18.0**. No private `MLFLOW_TRACKING_URI` was configured,
so the read-only probe used the URI from the committed Elan V1 receipt.
`GET /health` and `GET /version` each timed out with a six-second socket
timeout. With `MLFLOW_HTTP_REQUEST_TIMEOUT=6` and
`MLFLOW_HTTP_REQUEST_MAX_RETRIES=0`, `MlflowClient.get_run()` for
`49774918321f4ccaac14f2dd34d555bd` failed with
`MlflowException / INTERNAL_ERROR`. The artifact check could not start
because run lookup failed. No logging, registry or infrastructure mutation
was attempted. The service owner should confirm the current approved
tracking URI and read reachability from the rehearsal environment, then
verify the known run and fitted file hash in
`docs/evidence/elan_v1_mlflow.json`.

### Resume the isolated schema preparation when private access is available

Use the existing private configuration in the current terminal. Set
`$env:RDS_DB = 'spbuy'`, verify `SELECT DATABASE()` returns `spbuy`,
and run the read-only `python -m src.db.training_data`
for the expected base-only cumulative identity and counts before any copy.
If the identity differs, stop and reconcile with the source owner.

Use #377's reviewed utility at `3125d8e` from its own checkout with the
same private connection settings. The default create operation refuses
an existing target. Use a fresh timestamp suffix and keep the generated
schema name for the next commands.

```powershell
$practice = 'spbuy_rehearsal_shajesh_' + [DateTimeOffset]::UtcNow.ToString('yyyyMMddHHmmss')
python -m src.db.practice_db create --source spbuy --target $practice
```

After successful creation, set `$env:RDS_DB = $practice` in the ETL
terminal. Use the read-only preflight in the earlier rehearsal section.
Confirm there are five expected base tables and only the
`labelled_orders` view. Compare `SHOW CREATE TABLE` for each table and
`SHOW CREATE VIEW labelled_orders` with `sql/schema.sql`, including
primary/foreign keys and business types. Check that every view dependency
uses the isolated schema. Compare each table count, the sole loaded
`base` batch and the PBI-32 cumulative identity with the verified source.
Then feed the result of `load_training_data()` into `partition_cumulative()`
using the approved evaluation config and reference directory to match the
train/selection/excluded counts above. Preserve only aggregate receipts.

Useful read-only metadata queries after selecting the isolated database:

```sql
SELECT DATABASE();
SHOW FULL TABLES;
SHOW CREATE VIEW labelled_orders;
SELECT VIEW_NAME, TABLE_SCHEMA, TABLE_NAME
FROM information_schema.VIEW_TABLE_USAGE
WHERE VIEW_SCHEMA = DATABASE();
SELECT TABLE_NAME, COLUMN_NAME, COLUMN_TYPE, IS_NULLABLE, COLUMN_KEY
FROM information_schema.COLUMNS
WHERE TABLE_SCHEMA = DATABASE()
ORDER BY TABLE_NAME, ORDINAL_POSITION;
SELECT TABLE_NAME, CONSTRAINT_NAME, COLUMN_NAME, REFERENCED_TABLE_SCHEMA,
       REFERENCED_TABLE_NAME, REFERENCED_COLUMN_NAME
FROM information_schema.KEY_COLUMN_USAGE
WHERE TABLE_SCHEMA = DATABASE()
ORDER BY TABLE_NAME, CONSTRAINT_NAME, ORDINAL_POSITION;
SELECT batch_id, status, customers_rows, orders_rows, labels_rows
FROM batch_runs;
```

No practice batch was submitted. #381 review, the Titus fitted interfaces,
the Shajesh V2 slot and official decision, isolated RDS access, and MLflow
readback still gate the full rehearsal. #240/#241 and #227 still need
actual complete rehearsal evidence.

### Isolated rehearsal copy verified — 28 November 2026

The SPBuy connection helper loaded the ignored rehearsal configuration.
A read-only session confirmed MySQL 8.4.11 and actual database `spbuy`.
The expected five base tables and `labelled_orders` view were present.
Before the copy, the source contained only the loaded `base` batch.

The create-only utility from #377 at `3125d8e` copied the approved baseline
to `spbuy_rehearsal_shajesh_20261128112838` in 101 seconds. We verified that
this revision's `sql/schema.sql` matched the ETL checkout before using it.

| Verified aggregate | Source | Isolated copy | Row mismatches |
| --- | ---: | ---: | ---: |
| batch_runs | 1 | 1 | 0 |
| customers | 901,312 | 901,312 | 0 |
| customer_snapshots | 901,312 | 901,312 | 0 |
| orders | 949,889 | 949,889 | 0 |
| labels | 950,318 | 950,318 | 0 |
| labelled_orders | 949,872 | 949,872 | — |
| fraud labels in labelled_orders | 104,422 | 104,422 | — |

The read-only reconciliation checked the actual isolated database, all
column types and nullability, key metadata and all copied values. Each
table used a primary-key join with null-safe comparisons and bytewise
comparison for text. Both schemas had the expected single loaded base
batch with identical metadata. The isolated `labelled_orders` view depends
only on the copy's `orders`, `labels` and `customer_snapshots`.
No writes targeted either shared schema.

No practice batch or full ETL was run. The isolated baseline copy is ready.

### Runner and tracking follow-up — 28 November 2026

This branch includes #381 at `e78a557` as an explicit review dependency.
Serial execution retains library thread defaults. Parallel execution records
effective workers and the CPU budget. The ETL setup rejects an invalid
`SPBUY_MODEL_NATIVE_THREADS` override before download or database access.
Elan's re-review is outstanding.

The documented team tracking endpoint returned HTTP 200 for `/health`.
`/version` and the local client both reported MLflow 3.18.0. The rehearsal
`.env` did not contain `MLFLOW_TRACKING_URI`, so the read-only check passed
the documented URI directly to `MlflowClient`. `get_run` returned
`98b706d480184199825fe1392e6c6dc4` as `FINISHED`. `list_artifacts` and
`download_artifacts` returned the saved V1 joblib; the SHA-256 matched
`docs/evidence/shajesh_v1.json`. Set the same URI privately for the ETL
process. No run or registry state was changed.

Both Titus artifacts at #388 `1445dfe` passed the shared runner and
fresh-process threshold checks on synthetic data. The fix is still open
and absent from this branch. Existing historical MLflow files are unchanged.
The eight-slot manifest still needs the reviewed Titus fix, the recorded
official Shajesh V1 decision in #171, and the completed #380 evaluation and
manifest integration. Then measure the full practice run and agree the
contingency for #227.

### Reviewed candidate and independent recovery checks

Candidate `8f7f149` includes main `9b3740e`, #381 `e78a557` and #388
`1445dfe`. Elan approved both dependency revisions. Both PRs remained
open and absent from main when tested. All eight manifest slots are
mandatory. Seven entrypoints resolved with matching source versions.
#380's `shajesh-forest-v2` is provisional and its slot is unassigned. #171
has no official Shajesh V1 decision. Four workers resolved to four Windows
spawn workers at seven native threads each. Tracking health returned 200
at the documented endpoint. Set `MLFLOW_TRACKING_URI` privately before rehearsal.

```powershell
python -W ignore -m unittest tests.test_titus_v1 tests.test_model_runner tests.test_model_runner_parallel tests.test_etl_preparation_integration tests.test_etl_failures tests.test_etl_orchestration tests.test_cumulative_partitions -q
```

**71 passed.** Fixture checks include both Titus artifact reloads, threshold
parity, worker failure, post-commit state, and parent logging for independent
successful tasks.

#### Public practice preparation

Run the public rehearsal URLs with `--prepare-only` and a separate output
root such as `artifacts/etl/public-component`. For the fatal validation
check, replace `practice_perf` in the batch ID and filenames with
`practice_missing_column`.

| Execution | Exit | Download (s) | Validate (s) | Clean (s) | Join (s) | Command wall (s) | Result |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| `20261128T124442Z-3ced16e3` | 1 | 1.740 | — | — | — | 2.958 | Download reported `PermissionError`. The immediate downloader probe succeeded. |
| `20261128T124536Z-1beb698a` | 0 | 0.214 | 0.650 | 1.156 | 0.756 | 3.810 | 20,000 joins, `prepared` |
| `20261128T124540Z-5bc3b9e4` | 0 | 0.238 | 0.650 | 1.166 | 0.745 | 3.870 | 20,000 joins, `prepared` |
| `20261128T124544Z-c21ff94d` | 1 | 1.079 | 0.013 | — | — | 2.107 | Missing `orders.payment_method` and `labels.is_fraud`. Downstream stages skipped. |

Manifest SHA-256:
`5bc2cd2c2ccb7a0e92d7a89d7aee3d93d4f8eb24a2f5cdae89d95602c08232cf`.
Preparation did not use evaluation references or write to RDS.
The downloaded `practice_perf` SHA-256 values were
`cfa9bf526cebb38589f52fcae4fbc8c2179f57830bdc8a99f262d57cb9ca8c0e` (customers),
`9c1c031ff296c6e267ba58bdacb79b30f57e77bcf4a1218788ffceddf86be0f1` (orders), and
`f13a1805491a6de35edf0f59c1f62b0f7499d2ebe8364512517d77956f889312` (labels).

#### Recovery against isolated MySQL

Reused the #371 cases with synthetic practice fixtures and a create-only
scratch schema `spbuy_rehearsal_shajesh_probe_f3aa1358893e` initialized from
`sql/schema.sql`. The fixed-name DROP/CREATE setup and teardown were
bypassed. The populated rehearsal schema still had just its base batch.
The scratch schema was retained.

| Case | Observed result |
| --- | --- |
| R01, unreachable RDS before load | `OperationalError` in 0.3 s. No batch row or payload change. |
| R02, injected second insert failure | Payload rolled back. Only the `failed` batch receipt persisted. |
| R03/R05, localhost tracking outage after commit | MySQL retained 200 committed orders and post-load state became `failed` after 4.3 s. Training result was synthetic. |
| R04, idempotent retry | Zero inserts across snapshots, orders and labels. The first retry returned to `pending` and skipped shared logging. With an isolated localhost MLflow server, the same case passed in 33.016 s, verified artifact readback and recorded `done`. |
| R06, partially repeated batch | Exactly 20 new orders once, then zero inserts in all three payload tables. |

The scratch checks exercised the loader and receipt stages directly. The
ETL command fixtures separately cover nonzero exits and parent-owned logging.
No full practice run or eight-model timing was recorded.
The local MLflow retry used the existing #371 synthetic fitted result and a
new SQLite tracking database. It wrote no shared tracking or registry state.

### Real practice_perf load and resume state

#86 and #229 component check at `6e14171`. The repository connection
helper loaded private settings. The guard checked the actual database
`spbuy_rehearsal_shajesh_20261128112838` and confirmed that `labelled_orders`
depends only on the schema's own orders, labels and customer snapshots.
View-definition SHA-256:
`777aec7e20a6268364270dced7f212c9023d9fd2e2bdd402b3ec201c3586af1e`.

Reused the downloaded files from public preparation
`20261128T124536Z-1beb698a`. All three byte lengths and SHA-256 values
matched the verified receipt above. The preparation had retained only cleaned
reports, so the same supported `clean_incoming` function reconstructed the
loader input in memory once. It reproduced the exact cleaning counts with
zero rejections or drops. Git blob IDs matched the immutable public source
commit pinned in the rehearsal command.

Before the write, the isolated schema had just the original base batch.
Temporary-table comparisons against the actual destination keys found zero
existing customer, snapshot, order or label keys for this batch. Expected
inserts therefore equalled retained rows. The check used
`load_cleaned_batch`, `load_counts` and `record_post_load` for both attempts.
Temporary joins reconciled all stored business values with null-safe binary
comparisons, including the labels' snapshot links.

| Table | First insert | First skip | Rerun insert | Rerun skip | Value mismatches |
| --- | ---: | ---: | ---: | ---: | ---: |
| Customer identities | 19,048 | 0 | 0 | 19,048 existing identities | 0 |
| Customer snapshots | 19,048 | 0 | 0 | 19,048 | 0 |
| Orders | 20,000 | 0 | 0 | 20,000 | 0 |
| Labels | 20,000 | 0 | 0 | 20,000 | 0 |

Both loader receipts reported zero updates and rejects. Load plus pending
receipt took 18.143 s on the first attempt and 14.765 s on the identical
rerun. These timings cover the loader and receipt. The separate value
checks and cumulative read run outside those measurements.

Both attempts left the batch `loaded` with `retrain_and_log: pending`.
The retry preserved the original start and finish timestamps, staged counts,
and the base batch's metadata. Destination totals after both attempts were
920,360 customers, 920,360 snapshots, 969,889 orders, 970,318 labels and two
batch records. The view returned 20,000 practice rows, of which 2,348 were
fraud, and all practice labels had the expected snapshot link.

The standard `load_training_data` reader fetched, checked and fingerprinted
969,872 labelled rows (106,770 fraud) in **237.154 s**. The 949,872-row base
subset retained `base_n949872_2d4cfc39f0d4`. The cumulative identity was
`base+practice_perf_n969872_447e327604d7`. That single standard-read
measurement exceeded the 180-second full-workflow budget by itself.

`partition_cumulative` resolved the approved references in **10.612 s**.
It returned 685,486 training rows, 142,034 unchanged frozen selection rows
and 284,386 excluded from fitting (including selection). All 20,000
practice orders belonged to first-seen customer groups and went to training.
No practice order entered selection or matched a frozen holdout customer.
The final-test reference stayed sealed. No model was fitted or scored, and
no MLflow write was made.

See [the aggregate receipt](evidence/practice_perf_rds_component.json) for
the exact input, dataset, view and reference hashes. #86 now has real
component evidence for the transaction, stored values, idempotency and
cumulative reading. #229 still needs all required training and logging
through the complete command. Resume via the pinned URL command above with
`--batch-id practice_perf`. Expect zero duplicate inserts and retain the
new execution receipt. This measures a resume, so keep first-load timing
separate when assessing the full budget.

### Eight-model candidate and measured cumulative read

This candidate pins #381 at e78a557, the approved artifact-only Titus fix
#388 at 1445dfe, and the open #380 forest at b3f52ff. The later Titus head
4eaf195 is excluded pending its nested-worker budget fix and re-review.
The Shajesh V2 slot is mandatory and uses src.ml.models.shajesh_v2:train.
All eight real entrypoints and version IDs were checked. The combined
runner/Titus/ETL fixture command passed 31 tests. The partition and reader
suite passed 22 tests.

The [recorded #171 designation](https://github.com/onlyronnie/ST1519-CA1-SPBuy/issues/171#issuecomment-7240187480)
identifies the #365 tree as Shajesh's baseline. The graded top-two decision
and team selection-round count remain open. The forest's local evaluation
failed the recall floor and stays in the required roster. Shared MLflow
health and version returned HTTP 200 and 3.18.0. Automatic approval review
declined the shared graded publication. The saved fit and repeat-safe
logging command are in [the V2 guide](shajesh_v2.md).

Read-only measurements used the populated rehearsal schema on Windows,
Python 3.13.3, pandas 3.1.1 and the pinned native connector 26.10.0.
The measured input remained base+practice_perf_n969872_447e327604d7.
Both drivers returned exactly equal frames after sorting by the canonical
order keys, with exact values, types and nulls. No rows or fields were removed.

| Measure | Observed time (s) |
| --- | --- |
| Standard fetch/check/version, earlier component | 237.154 |
| Standard instrumented repeat | 29.598 |
| Native compressed repeats | 31.406, 31.750, 37.482, 66.635 |
| Partition resolver before, paired comparison | 12.835, 12.768 |
| Partition resolver after reusing checked references | 10.230, 10.537 |
| Server iterator root, separate EXPLAIN ANALYZE | 15.191 for 969,872 rows |

A standard retry with a 60 s SQL ceiling failed with MySQL 3024. The
instrumented successful run used a 360 s ceiling. Driver execution
includes server execution, buffered transfer and driver decoding, so a
network-only duration is unavailable. The separate server-side run
returned only the plan. Do not subtract it as if it were part of the same
client observation. Observed client phases included connection 0.26–2.04 s,
driver execute 20.81–59.83 s, result fetch 0.12–0.14 s, frame construction
and connection return 4.32–6.06 s, validation 0.15–0.22 s and canonical
versioning 1.53–2.25 s. Peak working set reached 1.41 GiB in the repeat
comparison, which kept a sorted reference frame in memory.

The old and optimized resolvers returned exactly identical training and
selection frames and aggregate exclusion counts on the same in-memory RDS
read. Keep the read profile configurable. Transport variability makes one
fast standard read or one fast compressed read an unsafe budget assumption.
See [the aggregate profile](evidence/practice_perf_read_profile.json).

```powershell
$env:RDS_DB = 'spbuy_rehearsal_shajesh_20261128112838'
python -m scripts.benchmark_cumulative_read --profile compressed --runs 2 --output artifacts/etl/read-compressed-new.json
python -m scripts.benchmark_cumulative_read --profile standard --runs 1 --statement-timeout-ms 360000 --output artifacts/etl/read-standard-new.json
```

No full resume or fresh-load rehearsal ran in this follow-up. The existing
practice_perf batch stays loaded with retraining and logging pending.

### Independent eight-model cumulative training — 29 November 2026

The read-only measurement used eecfdb0, verified against the live #361
branch. It includes Titus artifact fix 1445dfe and excludes 4eaf195.
A search of local runner receipts found refit-only and fixture runs, and
no equivalent complete result. The protected schema still held the
committed practice_perf batch with retraining and logging pending when
the runner started. The measurement made no database or MLflow writes.

The standalone driver used get_engine and load_training_data with the
compressed reader, then prepare_request and run_manifest. It verified
base+practice_perf_n969872_447e327604d7: 969,872 cumulative, 685,486 train,
142,034 frozen selection and 284,386 excluded from fitting, including
selection. All 20,000 practice rows entered training. Recipes used seed 42
and required five-fold grouped CV and final fits. No selection-based tuning
or final-test reference access occurred.

| Mandatory task | Complete task time (s) | Fit and local artifact verification |
| --- | ---: | --- |
| veron-v1 | 39.750 | Pass |
| elan-v1 | 48.974 | Pass |
| titus-v1 | 110.275 | Pass |
| shajesh-v1 | 39.286 | Pass |
| elan-v2 | 44.976 | Pass |
| veron-v2 | 48.268 | Pass |
| titus-v2 | 400.785 | Pass |
| shajesh-v2 | 92.149 | Pass |

Every fitted file matched its recorded SHA-256, reloaded and reproduced
the saved threshold rule on six synthetic probes, including an unknown
category. Original outcomes and fitted files are retained locally under
artifacts/runner/cumulative-practice-eecfdb0-20261129/models.
[Aggregate receipt](evidence/cumulative_eight_model_training.json)

The read/check/version phase took 32.280 s. Partitioning and request
validation took 25.248 s, with 64.760 s total preparation including the
connection and schema checks. The runner call took 461.691 s including its
initial request validation. Its internal dispatch and task clock was
455.670 s. The worker that ran Elan V1 then Titus V2 carried 449.759 s
of observed task work. Titus V2 alone exceeded 180 s. The driver measured
527.545 s through separate local artifact verification, excluding initial
Python imports, public download, load and shared logging.

Windows spawn used four workers, 28 available CPUs and seven allocated
native threads per worker. Input serialization took 1.258 s for
121,470,651 bytes. Worker readiness took 3.959–4.010 s, including
0.521–0.540 s to read the snapshot per worker. The 0.5 s sampler recorded
4,483,121,152 bytes peak summed process-tree RSS and only 224,079,872 bytes
minimum available host RAM. Summed RSS can double-count shared pages,
sampling can miss spikes, and host available memory includes other apps.

For Titus, the next benchmark should put nested CV under the runner's
single CPU and memory budget and verify fold scores, thresholds and reload
parity at the reviewed revision. This is training-only functional evidence.
The complete shared resume, fresh-load timing, remote verification and
team contingency remain outstanding. When MLflow returns, search the saved
base V2 logging identity before retrying publication. Reconcile any existing
run and use its saved artifact rather than fitting or scoring it again.

### Per-task resource budgets — 29 November 2026

#226/#227/#230. The runner supports optional native_threads (a cap within
the existing parallel allocation) and dispatch_priority. Serial library
defaults and manifest report order are unchanged. The two Titus tasks cap
native threads at one, and Titus V2 is submitted first in parallel. Elan
keeps the configured allocation. No model or evaluation code changed.
The Windows-focused runner suites passed 25 tests.

A training-only profile at 0e88dd2 refit four real models on 665,486
approved training rows. No CV or selection evaluation occurred here.
Two capped workers used less memory with a similar dispatch wall time.
The score check compared 257 training probes per artifact to the uniform
run, with maximum absolute difference below 3e-16.

| Profile | Refit dispatch (s) | Titus V2 refit (s) | Peak summed RSS (GiB) | Peak private commit (GiB) |
| --- | ---: | ---: | ---: | ---: |
| Four workers, seven threads each | 58.066 | 55.149 | 2.21 | 9.32 |
| Two workers, Titus one, others seven | 58.851 | 54.871 | 1.53 | 5.80 |
| Four workers, Titus one, others seven | 57.624 | 53.444 | 2.30 | 9.41 |

[Refit profile](evidence/cumulative_task_budget_refits.json)

At 4356c05 the full standalone cumulative runner used two Windows spawn
workers on 28 available CPUs. Set SPBUY_MODEL_NATIVE_THREADS=7 to reproduce
the tested ceiling for the other tasks. The same RDS fingerprint and frozen
train/selection/exclusion counts matched. All eight required tasks completed
their grouped CV and final fitting, and all eight artifacts passed hash,
reload and their own saved-threshold prediction checks. No database write,
post-load transition, shared ETL logging or final-test access occurred.

| Measure | Earlier four-worker run (s) | Budgeted two-worker run (s) |
| --- | ---: | ---: |
| Read, checks and fingerprint | 32.280 | 145.681 |
| Partition and request | 25.248 | 19.031 |
| Preparation overall | 64.760 | 171.933 |
| Runner call | 461.691 | 313.060 |
| Runner internal clock | 455.670 | 309.389 |
| Titus V2 complete task | 400.785 | 305.242 |
| Preparation through local verification | 527.545 | 486.110 |

Titus V2 ran alone on the longest worker lane. The earlier run had it
queued after Elan V1 on a 449.759 s task lane. The 148.631 s runner
improvement combines worker count, dispatch, caps and host conditions.
The refits did not show a large one-thread speedup by itself. Peak sampled
process-tree RSS fell from 4.18 GiB to 2.57 GiB. The new run recorded
6.94 GiB peak summed Windows private commit and 7.28 GiB minimum host
available RAM. The old run had only 214 MiB minimum available and no
comparable private commit or paging series. Five active-run host paging
snapshots showed 0–11 pages in per second, zero pages out and steady
935 MiB pagefile usage. They cannot attribute the earlier slowdown to
paging. RSS may double-count shared pages, and sampling can miss peaks.

The driver preserved its original exit 1 from requiring bit-exact PR-AUC.
The Titus V1/V2 PR-AUC differences were 5.55e-17 and 5.97e-11. A separate
check compared saved aggregate values within 1e-9 and required exact
confusion counts. It passed for all eight. Synthetic score and threshold
deltas were below 1e-9 and all probe flags were identical. No comparison
required another fit or selection scoring. [Full measurement](evidence/cumulative_task_budget_training.json)

Titus V2 alone still exceeds 180 s. Its next revision needs an explicit
inner-worker reservation from the shared runner or serial inner folds
under task-level execution. Verify combined Windows spawn, CPU and memory
limits, OOF score and decision parity, exact confusion counts and CV plus
refit timing before using nested CV. The rejected 4eaf195 remains excluded.

The standalone run does not include fresh download/load or verified shared
ETL logging. The isolated batch remains pending, and repeatable full ETL
and the team contingency remain open. The independent base V2 publication
was verified in MLflow as run 267d69beb94e40ce81feb51ccf66ebb2, model
m-945ebd65a7334cc7938437a3219a7c03. No base refit or rescoring occurred.

### Saved cumulative publication and recovery — 29 November 2026

Run these from the ETL worktree. Use the configured team MLflow URI for
publication. The comparator is local and does not call a learner.

```powershell
python -m scripts.compare_saved_runner artifacts/runner/cumulative-practice-eecfdb0-20261129 artifacts/runner/cumulative-practice-budgeted-20261129
python -m scripts.publish_saved_cumulative artifacts/runner/cumulative-practice-budgeted-20261129 --record-recovery
```

The corrected comparison exited 0 on the existing receipts. It uses an
absolute tolerance of 1e-9 for floating metrics and recorded probe/threshold
deltas, allowing harmless last-place differences between native execution
paths. It keeps identity, population, confusion counts, saved probe decisions
and each artifact's own checksum exact. These receipts establish aggregate
and synthetic-probe parity. Full per-row decision parity was not measured.
The original strict driver exit 1 remains in the history.

The publication command validates the original source, manifest, evaluation
config, dataset, references, task roster, fitted hashes and thresholds. The
Titus artifact wrapper has no embedded model settings. For those two tasks
the command reads the saved metadata sidecar and checks its identity,
selection metrics, rows, threshold and folds before passing its settings
to the existing logger. The first preflight stopped on missing settings
before any MLflow write. No model code or original receipt was changed.

On retry, reconcile each exact logging identity across shared experiments.
The command reuses already verified receipts for matching active, finished
runs. An unresolved partial or duplicate run stops that task. It uses the
existing loader's post-load receipt API only after all eight shared results
are verified and the same isolated practice batch and cumulative fingerprint
have been confirmed. It does not fit, score, download input CSVs, or load
the batch.

Actual recovery verified eight real runs in experiment 8 and confirmed
the downloaded original hashes and fresh-process reloads. Seven passed
on the first attempt. The cumulative Shajesh V2 logger returned
MODEL_LOGGING_OR_READBACK_FAILED. The exact identity search found one
active FINISHED run, 109614933d0d462f8dc9dd1c88e5c462, and one ready
linked model. The retry verified that same run without creating another.

The first recovery attempt stopped at configuration lookup after remote
checks. The command now loads the ignored ETL checkout configuration
explicitly. The retry reused all eight remote receipts, verified the
isolated schema, view and cumulative fingerprint, then appended the
existing post-load completion receipt. practice_perf remains loaded, its
post-load state is done, and earlier history is retained. No batch was
loaded again. The staged workflow does not establish first-load or
one-command end-to-end timings, repetition or the 180 s contingency.

16 focused tests passed. [Comparison, remote and recovery receipts](evidence/cumulative_saved_recovery.json)

### Fresh-load rehearsal with reserved inner workers

Candidate 91fde5c integrates Titus #388 at 3d06be9. Two outer workers
used a seven-native-thread slot budget. Titus V2 reserved three threads
in its slot, one for the parent and one per each of its two children.
Admission used 9.30 GiB available RAM against 4 GiB for outer workers,
2 GiB for children and 2 GiB host headroom. The allowance is a conservative
estimate and lasts until pool shutdown, including idle child processes.
Insufficient child capacity falls back to serial inner folds. The
task-local configuration and output order remain isolated.

The existing create-only utility copied the base into
spbuy_rehearsal_shajesh_20261129_inner2 in 94.086 s. The copy had the
expected five table counts, a local-only labelled view and baseline
fingerprint base_n949872_2d4cfc39f0d4. Copy and baseline guard time were
outside the measured invocation. The original rehearsal schema was
preserved. The first invocation exited 1 at a download PermissionError
in 6.140 s, before any database write.

Execution 20261129T060518Z-d57d3109 exited 0 in **727.834 s** from
invocation through verified artifacts. The pinned public batch inserted
19,048 snapshots and 20,000 each of orders and labels, with zero skips,
updates or rejects. The read returned 969,872 labelled rows and cumulative
fingerprint base+practice_perf_n969872_447e327604d7. All eight mandatory
fits and linked MLflow artifacts verified, and the batch reached done.

| Stage | Seconds |
| --- | ---: |
| Public download | 0.310 |
| Validation | 0.995 |
| Cleaning | 1.666 |
| Join | 0.730 |
| Transactional load | 32.195 |
| Cumulative read | 91.000 |
| Training stage | 273.420 |
| Shared logging and readback | 320.429 |

Partition and request construction took 14.742 s within training; the
internal runner clock was 255.664 s. Titus V2 took 188.237 s with both
children admitted and overlapped six mandatory tasks. The prior budgeted
task took 305.242 s on a different invocation. The 0.5 s sampler observed
3.52 GiB summed tree RSS, 7.78 GiB summed private commit, eight processes
and 6.74 GiB minimum available host memory. Shared pages can count twice
in RSS, and sampling may miss short spikes.

57 focused tests passed before execution. The nested-failure continuation
test passed separately afterward. A 600-row synthetic comparison showed
identical fold assignments, OOF scores, thresholds and decisions for one
versus two inner workers. The representative cross-run comparison did
not pass: five tasks changed aggregate metrics beyond 1e-9, Veron V2
probe scores or threshold also moved beyond 1e-9, and Shajesh V2 changed
a synthetic probe decision. Every artifact still passed its own hash,
reload and threshold rule. Cross-run parity is unresolved; the mismatch
also affects models unchanged by the Titus dependency. The query does
not guarantee row ordering, while the fingerprint sorts keys before
hashing and the training partition preserves source ordering. This is a
reproducibility hypothesis to test on pinned ordered inputs, not an
established cause. No full per-row decision comparison was made.

Shared logging and verification were the largest stage, and training
alone also exceeded 180 s. Repeatability, representative parity and the
shared-service restart were still pending at the time of this run.
The later [app restart evidence](demo_checklist.md#reviewed-candidate-recovery-evidence)
is now available. A team-agreed timing contingency remains open.
Use the prior 8bd3589 source for the previous saved-run recovery command;
the recovery tool pins the source that produced those earlier fits.

[Fresh execution, failure, timing and model receipts](evidence/fresh_inner_budget_rehearsal.json)

### Controlled input ordering and logging follow-up

Cumulative preparation now sorts eligible training rows by the unique
`(country_code, order_id)` key and resets the training index before dispatch.
The frozen selection reference retains its original order. This prevents
RDS result ordering from changing grouped folds or row order inside the fits.
It leaves row values, labels, customer exclusion, references and dataset
identities intact. Previously fitted artifacts and their historical receipts
remain valid records of their respective invocations.

Use the saved source revision for recovery of previously published results.
The bundled-source digest participates in the logging identity. A recovery
using another revision could resolve a different identity.

[Controlled training and logging measurements](training_timing.md#fresh-practice-timing-and-logging-profiling)

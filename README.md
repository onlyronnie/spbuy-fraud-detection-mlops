# ST1519-CA1-SPBuy
Agile MLOps CA1 - SP-buy Fraud Detection

## Quick start: set up, check and run a practice batch

The full deployment and run guide is [docs/run_guide.md](docs/run_guide.md). In short, from the repository root
(Python 3.13, see the guide):

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env        # then fill in the RDS settings privately (see guide section 2)
python -m src.db.connection        # expects: Read OK ... Rollback OK
```

Practice batch (use your own practice copy, as described in guide sections 5 and 6). Run this block and check that the last command prints the name of your practice copy before you load anything.

```powershell
$practiceDb = "spbuy_test_yourname"  # replace yourname with your own name
python -m src.db.practice_db create --target $practiceDb
$env:RDS_DB = $practiceDb
python -c "from src.db.connection import get_engine; print(get_engine().connect().exec_driver_sql('SELECT DATABASE()').scalar())"
```

Once the database check matches, download the three files and use the folder printed by `VALIDATED`. Run the load in the same terminal: `$env:RDS_DB` is only set there, and a new terminal would load into `spbuy`.

```powershell
$base = "https://raw.githubusercontent.com/onlyronnie/spbuy-practice-batches/main"
python -m src.etl.cli --customers-url "$base/customers_practice_valid.csv" --orders-url "$base/orders_practice_valid.csv" --labels-url "$base/labels_practice_valid.csv"
$batchFolder = "data/incoming/REPLACE_WITH_EXECUTION_ID"   # paste the execution_id from the VALIDATED line, e.g. 20261129T174632Z-b4606131
python -m src.db.load --incoming --data-dir $batchFolder --batch-id practice_valid
```

The guide also covers the settings in `.env.example`, the repository layout, the MySQL schema and customer snapshots,
the MLflow server on Elastic Beanstalk, logs and evidence, the champion alias, the branch and PR workflow, recovery
after a Learner Lab restart, and MLflow backup and restore.
For the full integrated workflow, including retraining and artifact verification,
use the [guarded one-command practice run](docs/run_guide.md#61-practice-run-permitted-data).

## Shajesh individual V1 walkthrough

Open [notebooks/19_shajesh_v1.ipynb](notebooks/19_shajesh_v1.ipynb) for the executed
Decision Tree walkthrough: approved inputs, features, preprocessing, grouped
training, evaluation, country diagnostics and artifact reload. It calls the same
model functions as the ETL. Setup and reproduction commands are in
[docs/shajesh_v1.md](docs/shajesh_v1.md#notebook-walkthrough).

## PBI-02: historical data-quality analysis

Use Python 3.11 or later with the packages in `requirements.txt`. Put the original
`customers_base.csv`, `orders_base.csv` and `labels_base.csv` in `data/raw/`.
The CSVs and generated `data/processed/` reports are Git-ignored.

Open `notebooks/02_quality.ipynb` in the project environment and run every cell.
It verifies PBI-01's source hashes, reports affected counts and examples, reconciles
the composite-key joins, and checks that the source files are unchanged.
The notebook works from either the repository or `notebooks/` directory.
An alternative input folder can be supplied through `SPBUY_DATA_DIR`.

The measured findings and proposed actions are in `docs/cleaning_rules.md`.
Elan and Veron must review unresolved rules and record actual decision evidence
before PBI-04. The analysis does not clean, delete or relabel source records.

Run the synthetic edge-case tests from the repository root:

```powershell
python -m unittest discover -s tests -v
```

To deliberately regenerate an **initial proposal** register from the original data:

```powershell
python -m src.data.quality --data-dir data/raw --register docs/cleaning_rules.md
```

This command replaces the register. Preserve any reviewed decisions and approval
links before regenerating it; simply rerunning the notebook does not overwrite them.

## PBI-27: start a batch from three CSV URLs

One command starts a new batch. Only the arguments change between batches; no
Python file is edited.

```powershell
python -m src.etl.cli --customers-url <URL of customers_XXX.csv> --orders-url <URL of orders_XXX.csv> --labels-url <URL of labels_XXX.csv>
```

| Input | Required | Meaning |
| --- | --- | --- |
| `--customers-url`, `--orders-url`, `--labels-url` | yes | public http(s) URLs of the three CSVs |
| `--batch-id` | no | defaults to the `XXX` part of the file names; needed if the names differ |
| `--out-dir` | no | default `data/incoming` (Git-ignored) |
| `--timeout` | no | seconds per download, default 60 |

Every run gets a new execution ID (e.g. `20261122T082837Z-e841f33a`). The batch ID,
the three URLs and the execution ID are logged first. The files are saved as
`data/incoming/<execution-id>/customers_<batch-id>.csv` (and orders, labels), which
the cleaner reads directly:
`python -m src.data.clean --data-dir data/incoming/<execution-id> --suffix <batch-id>`.

Example output:

```text
INFO Batch start | batch_id=practice_valid | execution_id=20261122T082837Z-e841f33a
INFO Input customers | http://127.0.0.1:8000/customers_practice_valid.csv
INFO Input orders    | http://127.0.0.1:8000/orders_practice_valid.csv
INFO Input labels    | http://127.0.0.1:8000/labels_practice_valid.csv
INFO Downloaded customers | 190 rows | 9 columns | 11080 bytes | sha256 936e2e40c660
INFO Downloaded orders    | 200 rows | 8 columns | 13555 bytes | sha256 577c716e38fd
INFO Downloaded labels    | 200 rows | 4 columns | 5644 bytes | sha256 ad659bc86c47
INFO Batch downloaded | batch_id=practice_valid | execution_id=20261122T082837Z-e841f33a | folder=data\incoming\20261122T082837Z-e841f33a
INFO Validation PASS_WITH_FLAGS | 0 fatal, 0 reject_rows, ... | report=data\incoming\20261122T082837Z-e841f33a\validation_report.csv
VALIDATED batch_id=practice_valid execution_id=20261122T082837Z-e841f33a validation=pass_with_flags rows_to_reject=0 folder=data\incoming\20261122T082837Z-e841f33a
Not run yet: clean (PBI-29), RDS load (PBI-31), retrain and MLflow log (PBI-34/35). Nothing was written to RDS.
```

The last line never says `OK` while later stages have not run (PBI-38). `run_status.json` in the
run folder records the stage reached, the status, the exit code and that RDS was not changed.
Failure tests: `docs/etl_test_matrix.md`.

If any file is unreachable (HTTP error, no connection, timeout), empty, header-only
or not a readable CSV, the command prints `Batch rejected` naming the file, keeps
nothing and exits with code 1. Column checks are PBI-28. Run logs: `docs/etl_batch_runs.md`.

## PBI-28: validate a batch before cleaning or RDS

The PBI-27 command validates every batch right after downloading it. To validate a
folder on its own:

```powershell
python -m src.data.validate --data-dir tests/fixtures/batches --suffix practice_valid --out data/processed/validation/practice_valid
```

Each check is `fatal` (whole batch stops), `reject_rows` (PBI-04 rejects those rows),
`flag` (cleaning repairs or reports it) or `pass`. The report is saved as
`validation_report.csv` and `validation_summary.json`. A fatal batch exits with code 2
and never reaches cleaning, RDS or retraining. Rules and evidence: `docs/validation_reports.md`.

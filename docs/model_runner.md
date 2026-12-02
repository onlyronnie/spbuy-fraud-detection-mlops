# Manifest-driven model runner

Owner Shajesh; #224/#225 under #46. Prepared 25 November 2026.
Depends on the shared interface PR #351. Code is available for review; real
four-student execution is not established by the synthetic tests.

## Execution boundary

`src.ml.runner.run_manifest(manifest, template, output_dir)` accepts a validated
PBI-33a TrainingRequest and a new execution directory. Every manifest task gets
its own copied partitions, copied protocol and artifact directory. The runner
imports that task's reviewed repository function, validates output/identity,
checks confusion totals and derived metrics, verifies fitted-file SHA-256 and
reloadability, then retains a timed task result before moving to the next task.
Model eligibility is separate from execution success: a technically valid fit
can miss the agreed recall floor and must not be silently promoted.

Exceptions, SystemExit, missing functions, malformed results, input mutation,
artifact errors and mandatory structured failures do not skip later independent
tasks. Mandatory failure makes the overall result unsuccessful; optional failure
is retained but does not fail the overall run in a demonstration. Every
production entry must be mandatory, including contributed V2/later versions;
an optional flag cannot hide a contributed model failure. Raw exception text
is not recorded.
KeyboardInterrupt aborts; hung-process timeouts and a 180-second deadline are
not implemented or claimed. They require actual workload measurements under
#226/#227, not a guessed timeout that hides unfinished training.

The runner does not obtain or approve data: the upstream PBI-18/32 caller must
resolve approved train/selection membership and exclude frozen final-test rows
and customer groups. The runner never accepts or opens a final-test reference.
The CLI bundle hashes establish unchanged transport, not human approval or
reference authenticity. Dataset/reference versions are retained in the report.
No registry action, champion decision, RDS write or MLflow logging is performed
by this module. Downstream ETL logging must also report its own failures.

## Manifest and roster

The production manifest requires mandatory V1 and V2 slots for all four
owners. Later versions are manifest-only additions. The [verified roster](training_timing.md#verified-roster)
records each implementation and review. Elan's two models resolve on main.
Open PR dependencies currently return `ENTRYPOINT_UNAVAILABLE`. A null
entrypoint with the reserved `unassigned` marker records a required slot
without an implementation and returns `IMPLEMENTATION_MISSING`.

Schema checks reject duplicate YAML keys, task IDs and student/version pairs,
unsafe entrypoints, absent required roster slots and optional production tasks.
Reports and models belong under ignored `artifacts/`.

## Reproduction

```powershell
python -m pip install -r requirements-runner.txt
python -m unittest discover -s tests -p test_model_runner.py -v
python -m src.ml.runner --manifest config/model_tasks_demo.yaml --demonstration --output-dir artifacts/runner/new-demo
```

The demo intentionally returns exit **1**: first success → forced mandatory
failure → last success, with all three per-task JSON records and summary.json.
This is synthetic infrastructure evidence, not three real student models.
Use a new output directory; existing evidence is never overwritten.

For real production, the upstream caller can call run_manifest directly, or
provide a private JSON bundle with exactly `train`, `selection`,
`evaluation_config`, `seed`, `dataset_version`. Each partition entry contains
`path` (relative to the bundle) and `sha256`; approved labelled CSVs preserve
string country/order/customer IDs. Then run:

```powershell
python -m src.ml.runner --input-bundle <verified-private-bundle.json> --record-timing --output-dir artifacts/runner/new-production-run
```

`--record-timing` requires a Git checkout with committed tracked changes. It records
the code revision, manifest and bundle hashes, environment, row counts, input
load duration and wall time alongside existing per-task durations.

Production remains incomplete until the real entrypoints and identifiers are
available, validated and benchmarked. Passing unit tests does not sign off #46.
Teammate review is pending.

# PBI-43 evidence (Titus)

Flow `titus-fraud-analytics`, deployment `titus-analytics`, served from `python -m src.analytics.titus.prefect_flow`
against a local Prefect server (`prefect server start`, 2026-11-28).

- `prefect_run_graph_and_artifacts.jpg`: run `ultra-stork` triggered from the deployment: Completed, 1 m 49 s, 11 task runs
  (create run folder, 3 x query RDS / analyse / save, publish report) and the markdown report + table artifacts.
- `prefect_run_logs.jpg`: the run's logs (live RDS reads, 949,872 rows in view, 0 excluded for the first analysis).

Each run writes charts, tables and summaries to `outputs/titus/runs/<timestamp>_<run name>/` (git-ignored).

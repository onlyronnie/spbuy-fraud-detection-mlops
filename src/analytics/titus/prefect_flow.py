"""PBI-43 (Titus): refresh my three Trust & Safety analyses in one Prefect flow.

Every run queries the live team RDS (never saved CSVs), rebuilds the three tables and charts,
writes them to a new per-run folder, and shows the results in the Prefect logs and as
artifacts (Artifacts tab) so analysts can read them in the UI.

The RDS is read once per run (combined_read.py), not six times, so a refresh stays well inside the
180 s limit even when the RDS is busy (PBI-44).

Analyses:
  verified-gap       query_1: unverified vs verified fraud gap by country and payment method
  cancel-value       query_2: past cancellation rate vs fraud by order value
  refund-payment     query_3: past refund frequency vs fraud by payment method

Run as a served deployment (from the repo root, with the Prefect server running):
    python -m src.analytics.titus.prefect_flow
Trigger a run:
    Prefect UI -> Deployments -> titus-fraud-analytics/titus-analytics -> Run -> Quick run
    or: prefect deployment run "titus-fraud-analytics/titus-analytics"
"""
import json
import time
from datetime import datetime
from pathlib import Path

from prefect import flow, get_run_logger, task
from prefect.artifacts import create_markdown_artifact, create_table_artifact
from prefect.cache_policies import NO_CACHE
from prefect.runtime import flow_run

from src.analytics.titus import combined_read, query_1, query_2, query_3
from src.db.connection import get_engine

REPO_ROOT = Path(__file__).resolve().parents[3]
RUNS_DIR = REPO_ROOT / "outputs" / "titus" / "runs"

ANALYSES = {
    "verified-gap": query_1,
    "cancel-value": query_2,
    "refund-payment": query_3,
}


@task(name="Create run folder")
def create_run_folder():
    """outputs/titus/runs/<timestamp>_<flow-run-name>/ so every run keeps its own charts and tables."""
    name = f"{datetime.now():%Y%m%d_%H%M%S}_{flow_run.name or 'local'}"
    folder = RUNS_DIR / name
    folder.mkdir(parents=True, exist_ok=False)
    get_run_logger().info("Run folder: %s", folder)
    return folder


@task(name="Query RDS", task_run_name="query-rds-all-analyses", retries=1, retry_delay_seconds=5,
      cache_policy=NO_CACHE)
def query_rds():
    """One GROUP BY over the live labelled_orders view for all three analyses (PBI-44 T03).
    Never cached: always fresh data."""
    engine = get_engine()
    try:
        groups = combined_read.load_groups(engine)
    finally:
        engine.dispose()
    get_run_logger().info("Read %d combined groups covering %s rows in view",
                          len(groups), f"{int(groups['total_orders'].sum()):,}")
    return groups


@task(name="Summarise", task_run_name="summarise-{analysis}", cache_policy=NO_CACHE)
def summarise(analysis, groups):
    """This analysis's summary (same numbers as its own SQL), from the shared read."""
    summary, total_rows, excluded = ANALYSES[analysis].summary_from_groups(groups)
    get_run_logger().info("%s: %d groups from %s rows in view, %s excluded",
                          analysis, len(summary), f"{total_rows:,}", f"{excluded:,}")
    return summary, total_rows, excluded


@task(name="Analyse and chart", task_run_name="analyse-{analysis}", cache_policy=NO_CACHE)
def analyse(analysis, loaded, folder):
    """Rates, sparse flags, chart and the Trust & Safety decision. Logged in full."""
    summary, total_rows, excluded = loaded
    module = ANALYSES[analysis]
    if analysis == "verified-gap":
        table, _, lines = module.report_from_gaps(module.build_gaps(summary), total_rows, excluded, folder)
    else:
        table, lines = module.report_from_summary(summary, total_rows, excluded, folder)
    get_run_logger().info("%s result:\n%s", analysis, "\n".join(lines))
    return table, lines


@task(name="Save table", task_run_name="save-{analysis}", cache_policy=NO_CACHE)
def save_outputs(analysis, table, lines, folder):
    """Table (.csv) and text summary (.txt) into this run's folder, plus a table artifact in the UI."""
    csv = folder / f"{analysis}_table.csv"
    table.to_csv(csv, index=False)
    txt = folder / f"{analysis}_summary.txt"
    txt.write_text("\n".join(lines) + "\n", encoding="utf-8")
    rows = json.loads(table.round(4).astype(str).where(table.notna(), None).to_json(orient="records"))
    create_table_artifact(key=f"titus-{analysis}-table", table=rows[:200],
                          description=f"{analysis}: first 200 groups (full table in {csv.name})")
    get_run_logger().info("Saved %s and %s", csv.name, txt.name)
    return {"table": csv, "summary": txt}


@task(name="Publish report", cache_policy=NO_CACHE)
def publish_report(sections, folder, seconds):
    """One markdown report in the Prefect UI (Artifacts tab) with every result."""
    out = ["# Titus - Trust & Safety fraud analytics",
           f"Run: `{flow_run.name}` | finished {datetime.now():%Y-%m-%d %H:%M:%S} | {seconds:.1f} s",
           f"Files: `{folder}`", ""]
    for analysis, lines in sections.items():
        out += [f"## {analysis}", "```", *lines, "```", ""]
    create_markdown_artifact(key="titus-fraud-analytics-report", markdown="\n".join(out),
                             description="Latest results of Titus's three analyses")


@flow(name="titus-fraud-analytics", log_prints=True)
def titus_fraud_analytics():
    """Query RDS once -> for each analysis: summarise, analyse and chart, save table -> publish one report."""
    started = time.perf_counter()
    folder = create_run_folder()
    sections = {}
    groups = query_rds()
    for analysis in ANALYSES:
        loaded = summarise(analysis, groups)
        table, lines = analyse(analysis, loaded, folder)
        save_outputs(analysis, table, lines, folder)
        sections[analysis] = lines
    seconds = time.perf_counter() - started
    publish_report(sections, folder, seconds)
    get_run_logger().info("All three analyses refreshed in %.1f s -> %s", seconds, folder)
    return str(folder)


if __name__ == "__main__":
    titus_fraud_analytics.serve(name="titus-analytics")

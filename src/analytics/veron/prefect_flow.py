"""PBI-43 (Veron): refresh my three Trust & Safety analyses in one Prefect flow.

Every run queries the live team RDS (never saved CSVs), rebuilds the three tables and charts,
writes them to a new per-run folder, and shows the results in the Prefect logs and as
artifacts (Artifacts tab) so analysts can read them in the UI.

PBI-44 T03: the RDS is read once per run (combined_read.py) instead of six full scans of the
labelled_orders view, so a refresh stays well inside the 180 s limit even when the RDS is busy.

Run as a served deployment (from the repo root, with the Prefect server running):
    python -m src.analytics.veron.prefect_flow
Trigger a run:
    Prefect UI -> Deployments -> veron-fraud-analytics/veron-analytics -> Run -> Quick run
    or: prefect deployment run "veron-fraud-analytics/veron-analytics"
"""
import json
import time
from datetime import datetime
from pathlib import Path

from prefect import flow, get_run_logger, task
from prefect.artifacts import create_markdown_artifact, create_table_artifact
from prefect.cache_policies import NO_CACHE
from prefect.runtime import flow_run

from src.analytics.veron import combined_read, query_1, query_2, query_3
from src.db.connection import get_engine

REPO_ROOT = Path(__file__).resolve().parents[3]
RUNS_DIR = REPO_ROOT / "outputs" / "veron" / "runs"

# key -> (module, chart file name, how to sort the result table)
ANALYSES = {
    "payment-collect": (query_1, "query_1_payment_collect.png", (["fraud_rate"], [False])),
    "country-collect": (query_2, "query_2_country_collect.png", (["country_code", "fraud_rate"], [True, False])),
    "payment-value": (query_3, "query_3_payment_value.png", (["payment_method", "value_band"], [True, True])),
}


@task(name="Create run folder")
def create_run_folder():
    """outputs/veron/runs/<timestamp>_<flow-run-name>/ so every run keeps its own charts and tables."""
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
    """This analysis's GROUP BY result (same numbers as its own SQL), from the shared read."""
    summary, total, excluded = ANALYSES[analysis][0].summary_from_groups(groups)
    get_run_logger().info("%s: %d groups from %s rows in view, %s excluded",
                          analysis, len(summary), f"{total:,}", f"{excluded:,}")
    return summary


@task(name="Analyse", task_run_name="analyse-{analysis}", cache_policy=NO_CACHE)
def analyse(analysis, summary):
    """Rates, sparse flags, headline numbers and the Trust & Safety decision. Logged in full."""
    module, _, (by, ascending) = ANALYSES[analysis]
    result = module.add_rates(summary).sort_values(by, ascending=ascending)
    if hasattr(module, "decision"):
        decision = module.decision(result)
    else:                                   # query_1's decision is its capped review queue
        decision = module.review_queue(result)[1]
    headline = module.headline(result)

    logger = get_run_logger()
    logger.info("%s result table:\n%s", analysis, result.to_string(index=False))
    logger.info("%s headline:\n%s", analysis, "\n".join(headline))
    logger.info("%s decision:\n%s", analysis, "\n".join(decision))
    return result, headline, decision


@task(name="Save chart and table", task_run_name="save-{analysis}", cache_policy=NO_CACHE)
def save_outputs(analysis, result, headline, decision, folder):
    """Chart (.png), table (.csv) and text summary (.txt) into this run's folder, plus UI artifacts."""
    module, chart_name, _ = ANALYSES[analysis]
    chart = Path(module.plot(result, folder / chart_name))
    table = folder / chart_name.replace(".png", ".csv")
    result.to_csv(table, index=False)
    summary = folder / chart_name.replace(".png", "_summary.txt")
    summary.write_text("\n".join(["Headline:", *headline, "", "Decision:", *decision]) + "\n",
                       encoding="utf-8")

    rows = json.loads(result.round(4).astype({"value_band": str} if "value_band" in result else {})
                      .to_json(orient="records"))
    create_table_artifact(key=f"veron-{analysis}-table", table=rows,
                          description=f"{analysis}: fraud orders, total orders, fraud rate per group")
    get_run_logger().info("Saved %s, %s, %s", chart.name, table.name, summary.name)
    return {"chart": chart, "table": table, "summary": summary}


@task(name="Publish report", cache_policy=NO_CACHE)
def publish_report(sections, folder, seconds):
    """One markdown report in the Prefect UI (Artifacts tab) with every headline and decision."""
    lines = [f"# Veron - Trust & Safety fraud analytics",
             f"Run: `{flow_run.name}` | finished {datetime.now():%Y-%m-%d %H:%M:%S} | {seconds:.1f} s",
             f"Files: `{folder}`", ""]
    for analysis, (headline, decision, files) in sections.items():
        lines += [f"## {analysis}", "**Decision**", *[f"- {d.strip().removeprefix('- ')}" for d in decision],
                  "", "**Headline**", "```", *headline, "```",
                  f"Chart: `{files['chart'].name}` | Table: `{files['table'].name}`", ""]
    create_markdown_artifact(key="veron-fraud-analytics-report", markdown="\n".join(lines),
                             description="Latest results of Veron's three analyses")


@flow(name="veron-fraud-analytics", log_prints=True)
def veron_fraud_analytics():
    """Query RDS once -> for each analysis: summarise, analyse, save chart/table -> publish."""
    started = time.perf_counter()
    folder = create_run_folder()
    groups = query_rds()
    sections = {}
    for analysis in ANALYSES:
        summary = summarise(analysis, groups)
        result, headline, decision = analyse(analysis, summary)
        files = save_outputs(analysis, result, headline, decision, folder)
        sections[analysis] = (headline, decision, files)
    seconds = time.perf_counter() - started
    publish_report(sections, folder, seconds)
    get_run_logger().info("All three analyses refreshed in %.1f s -> %s", seconds, folder)
    return str(folder)


if __name__ == "__main__":
    veron_fraud_analytics.serve(name="veron-analytics")

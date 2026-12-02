"""PBI-12 smoke test: log a test run to the MLflow server, then read it back.

Usage:  python deploy/mlflow/smoke_test.py [tracking_uri]
Default tracking URI: MLFLOW_TRACKING_URI env var, else http://localhost:5000
Exit code 0 only if the params, metric and artifact all come back unchanged.
"""
import os
import sys
import tempfile
from pathlib import Path

# MLflow prints an emoji; the default Windows console (cp1252) cannot encode it and crashes.
for _s in (sys.stdout, sys.stderr):
    _s.reconfigure(encoding="utf-8", errors="replace")

import mlflow
from mlflow.tracking import MlflowClient

uri = sys.argv[1] if len(sys.argv) > 1 else os.environ.get("MLFLOW_TRACKING_URI") or "http://localhost:5000"
mlflow.set_tracking_uri(uri)
print(f"client mlflow {mlflow.__version__} -> {uri}")

mlflow.set_experiment("pbi12-smoke-test")
params = {"model": "dummy", "seed": "42"}
metric = 0.87
artifact_text = "pbi12 test artifact"

with mlflow.start_run(run_name="pbi12-test-run") as run:
    mlflow.log_params(params)
    mlflow.log_metric("recall", metric)
    with tempfile.TemporaryDirectory() as tmp:
        f = Path(tmp) / "hello.txt"
        f.write_text(artifact_text)
        mlflow.log_artifact(str(f))
    run_id = run.info.run_id
print("logged run", run_id)

client = MlflowClient()
got = client.get_run(run_id)
assert got.data.params == params, got.data.params
assert abs(got.data.metrics["recall"] - metric) < 1e-9, got.data.metrics
assert [a.path for a in client.list_artifacts(run_id)] == ["hello.txt"]
with tempfile.TemporaryDirectory() as tmp:
    local = client.download_artifacts(run_id, "hello.txt", tmp)
    assert Path(local).read_text() == artifact_text
print("retrieved params, metric and artifact OK")
print("RUN_ID=" + run_id)

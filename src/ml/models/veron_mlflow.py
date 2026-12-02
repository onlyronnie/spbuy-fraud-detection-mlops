"""PBI-20 / PBI-25 (Veron): log a finished V1/V2 result to the shared MLflow server, and let a
teammate check it from another laptop.

log   reads <artifact-dir>/result.json (written by veron_v1.py or veron_v2.py), checks the saved model
      file still has the SHA-256 recorded at training time, then logs one run: tags, params, metrics,
      result.json, a small probe file and the fitted pipeline as the run's model.
read  (any teammate) finds the run by ID, checks tags/params/metrics, loads the model through the
      run's logged-model ID and confirms it reproduces the probe predictions saved at log time.

Usage (repo root; MLFLOW_TRACKING_URI comes from .env via src/config.py):
    python -m src.ml.models.veron_mlflow log  --artifact-dir artifacts/veron_v1/run1
    python -m src.ml.models.veron_mlflow log  --artifact-dir artifacts/veron_v2/run1
    python -m src.ml.models.veron_mlflow read --run-id <RUN_ID>

The logged model is a ThresholdedModel: predict() applies the decision_threshold chosen on the
training folds (also stored as a param and a tag); predict_proba() gives the raw scores.
"""
import argparse
import hashlib
import json
import subprocess
import sys
import tempfile
from pathlib import Path

for _stream in (sys.stdout, sys.stderr):   # MLflow prints an emoji; the default Windows console cannot encode it
    _stream.reconfigure(encoding="utf-8", errors="replace")

import joblib
import mlflow
import mlflow.sklearn
import numpy as np
import pandas as pd
from mlflow.tracking import MlflowClient

from src.config import load_settings

EXPERIMENT = "spbuy-veron-models"      # team convention: spbuy-<student>-models
METRIC_KEYS = ("precision", "recall", "f1", "true_negatives", "false_positives", "false_negatives",
               "true_positives", "support_fraud", "support_total", "flagged_rate")
AMOUNTS = (5.0, 30.0, 120.0, 450.0, 1500.0, 60.0)
PBI_BY_VERSION = {"veron-v1-logreg": "PBI-20", "veron-v2-logreg-crosses": "PBI-25"}
# skops only loads types it trusts. numpy.dtype: the fitted OneHotEncoder's output dtype (plain data).
# ThresholdedModel and CountryCrosses: our own reviewed classes from this repository.
TRUSTED_TYPES = ["numpy.dtype", "src.ml.models.veron_v1.ThresholdedModel",
                 "src.ml.models.veron_v2.CountryCrosses"]


def sha256_of(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def load_checked(artifact_dir):
    """The saved result and its own fitted pipeline, only if the file is unchanged since training."""
    result = json.loads((Path(artifact_dir) / "result.json").read_text(encoding="utf-8"))
    if result.get("status") != "success":
        raise SystemExit("Only a successful training result can be logged")
    path = Path(result["artifact"]["path"])
    if sha256_of(path) != result["artifact"]["sha256"]:
        raise SystemExit(f"{path} changed since training (SHA-256 differs); not logging it")
    return result, joblib.load(path)      # our own file, hash checked above


def probe_rows(pipeline):
    """Synthetic input rows (no real orders) covering every learned category plus one row with
    missing numbers. Used as the input example and to prove a reloaded model is the same model."""
    encoder = pipeline.named_steps["prepare"].named_transformers_["categories"].named_steps["encode"]
    payment, collect, country = (list(values) for values in encoder.categories_)
    rows = []
    for i in range(max(len(payment), len(collect), len(country), len(AMOUNTS))):
        amount = AMOUNTS[i % len(AMOUNTS)]
        rows.append({"log_order_value": float(np.log1p(amount)),
                     "order_value_per_item": amount / (1 + i % 3),
                     "payment_method": str(payment[i % len(payment)]),
                     "collect_type": str(collect[i % len(collect)]),
                     "country_code": str(country[i % len(country)])})
    rows.append({**rows[0], "log_order_value": float("nan"), "order_value_per_item": float("nan")})
    return pd.DataFrame(rows)


def code_commit():
    try:
        return subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True,
                              check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def connect():
    mlflow.set_tracking_uri(load_settings().require_mlflow())
    print(f"client mlflow {mlflow.__version__} -> {mlflow.get_tracking_uri()}")


def log_result(artifact_dir, experiment=EXPERIMENT, allow_duplicate=False, serialization="skops"):
    result, pipeline = load_checked(artifact_dir)
    details = result["details"]
    connect()
    mlflow.set_experiment(experiment)

    sha = result["artifact"]["sha256"]
    # Only a FINISHED run counts; a run that failed part-way (status FAILED) has no usable model.
    earlier = mlflow.search_runs(experiment_names=[experiment],
                                 filter_string=f"tags.artifact_sha256 = '{sha}' and attributes.status = 'FINISHED'")
    if len(earlier) and not allow_duplicate:
        raise SystemExit(f"This model is already logged as run {earlier['run_id'].iloc[0]}; not logging it twice")

    probe = probe_rows(pipeline)
    expected = pipeline.predict_proba(probe)[:, 1].tolist()
    with mlflow.start_run(run_name=result["model_version"]) as run:
        mlflow.set_tags({
            "student": result["student_id"], "model_version": result["model_version"],
            "pbi": PBI_BY_VERSION.get(result["model_version"], "unknown"), "purpose": "graded-model",
            "contract_version": result["contract_version"],
            "dataset_version": result["dataset_version"], "protocol_version": details["protocol_version"],
            "selection_reference": details["selection_reference"],
            "reference_sha256": details["reference_sha256"], "artifact_sha256": sha,
            "decision_threshold": repr(details["threshold"]), "code_commit": code_commit(),
        })
        mlflow.log_params({
            "model": details["model"], **{f"model_{k}": v for k, v in details["settings"].items()},
            "seed": details["seed"], "features": ",".join(details["features"]),
            "encoded_columns": details["encoded_columns"], "decision_threshold": details["threshold"],
            "threshold_rule": details["threshold_rule"], "train_rows": details["train_rows"],
            "train_fraud": details["train_fraud"], "sklearn": details["sklearn"],
        })
        mlflow.log_metrics({**{k: float(result["metrics"][k]) for k in METRIC_KEYS},
                            "cv_precision": details["cv_precision"], "cv_recall": details["cv_recall"],
                            "train_seconds": details["elapsed_seconds"]})
        mlflow.log_dict(result, "result.json")
        mlflow.log_dict({"rows": probe.to_dict(orient="list"), "predict_proba": expected}, "probe.json")
        # Default: MLflow 3.x skops format (no arbitrary code on load; only TRUSTED_TYPES load).
        # Fallback: cloudpickle, the same format the team's ETL logger (src/ml/tracking.py) uses.
        # Input example skips the NaN row.
        options = ({"skops_trusted_types": TRUSTED_TYPES} if serialization == "skops"
                   else {"serialization_format": "cloudpickle"})
        info = mlflow.sklearn.log_model(pipeline, name="model", input_example=probe.iloc[:5], **options)
        run_id = run.info.run_id
    print(json.dumps({"experiment": experiment, "run_id": run_id, "run_name": result["model_version"],
                      "model_uri": info.model_uri, "artifact_sha256": sha}, indent=2))
    print(f"\nA teammate checks it with:\n  python -m src.ml.models.veron_mlflow read --run-id {run_id}")
    return run_id


def check(label, ok, detail=""):
    print(f"  [{'OK' if ok else 'FAIL'}] {label} {detail}".rstrip())
    return bool(ok)


def read_run(run_id):
    connect()
    client = MlflowClient()
    run = client.get_run(run_id)
    tags, params, metrics = run.data.tags, run.data.params, run.data.metrics
    ok = check("run found by its ID", run.info.run_id == run_id, f"(status {run.info.status})")
    ok &= check("student and model tags", bool(tags.get("student")) and bool(tags.get("model_version")),
                f"({tags.get('student')}, {tags.get('model_version')})")
    ok &= check("dataset and protocol recorded", bool(tags.get("dataset_version")) and bool(tags.get("protocol_version")))
    ok &= check("selection metrics and confusion counts", set(METRIC_KEYS) <= set(metrics),
                f"(precision {metrics.get('precision', float('nan')):.4f}, recall {metrics.get('recall', float('nan')):.4f})")
    ok &= check("decision threshold logged", "decision_threshold" in params, f"({params.get('decision_threshold')})")

    model_ids = [m.model_id for m in run.outputs.model_outputs]     # MLflow 3.x: the model is its own entry
    ok &= check("run has a logged model", bool(model_ids))
    if model_ids:
        model = mlflow.sklearn.load_model(f"models:/{model_ids[0]}")
        with tempfile.TemporaryDirectory() as folder:
            saved = json.loads(Path(client.download_artifacts(run_id, "probe.json", folder)).read_text())
        rows = pd.DataFrame(saved["rows"])
        scores = model.predict_proba(rows)[:, 1]
        same = np.allclose(scores, saved["predict_proba"], rtol=0, atol=1e-12)
        ok &= check("model loads and reproduces the logged probe predictions", same, f"({len(rows)} rows)")
        # The saved file must make the reported decisions itself, not predict()'s default 0.5.
        logged = float(params.get("decision_threshold", "nan"))
        applies = (getattr(model, "threshold", None) == logged and np.array_equal(
            np.asarray(model.predict(rows)).astype(int), (scores >= logged).astype(int)))
        ok &= check("model's predict() applies the logged decision threshold", applies, f"({logged})")
    print("\nRESULT:", "PASS" if ok else "FAIL")
    return ok


def main(argv=None):
    parser = argparse.ArgumentParser(description="Log or check Veron's model run in shared MLflow (PBI-20/25).")
    sub = parser.add_subparsers(dest="mode", required=True)
    log_cmd = sub.add_parser("log")
    log_cmd.add_argument("--artifact-dir", required=True)
    log_cmd.add_argument("--experiment", default=EXPERIMENT)
    log_cmd.add_argument("--allow-duplicate", action="store_true")
    log_cmd.add_argument("--serialization", choices=("skops", "cloudpickle"), default="skops",
                         help="use cloudpickle only if skops refuses the model")
    read_cmd = sub.add_parser("read")
    read_cmd.add_argument("--run-id", required=True)
    args = parser.parse_args(argv)
    if args.mode == "log":
        log_result(args.artifact_dir, args.experiment, args.allow_duplicate, args.serialization)
        return 0
    return 0 if read_run(args.run_id) else 1


if __name__ == "__main__":
    sys.exit(main())

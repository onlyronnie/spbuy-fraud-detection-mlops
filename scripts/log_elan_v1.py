"""Log Elan's trained V1 (PBI-20, #167) to the shared MLflow server.

Logs the run that scripts/train_elan_v1.py (or train_elan_v2.py with --version v2) already
produced; nothing is retrained and
no data split is read. The model is NOT registered (registry is PBI-22, for the top two).

    python -m scripts.log_elan_v1 --run-dir data/processed/models/elan_v1_run1
        --tracking-uri http://<server> --receipt docs/evidence/elan_v1_mlflow.json
"""

import argparse
import hashlib
import json
import shutil
import subprocess
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import joblib
import mlflow
from mlflow.models import infer_signature

from src.ml.models.elan_v1_mlflow import ElanV1PyFunc, example_orders

EXPERIMENT = "spbuy-elan-models"
ROOT = Path(__file__).resolve().parents[1]
CODE_FILES = ["src/ml/features.py", "src/ml/training_contract.py", "src/ml/models/__init__.py",
              "src/ml/models/elan_v1.py", "src/ml/models/elan_v2.py", "src/ml/models/elan_v1_mlflow.py"]
VERSIONS = {"v1": {"pbi": "PBI-19/PBI-20", "purpose": "graded-v1"},
            "v2": {"pbi": "PBI-25", "purpose": "graded-v2"}}


def sha256_of(path):
    with open(path, "rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def stage_code(folder):
    """Copy only the modules V1 needs into folder/src (no other students' code, no caches)."""
    for relative in CODE_FILES:
        target = folder / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / relative, target)
    return str(folder / "src")


def git_commit():
    try:
        return subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True,
                              text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def log_v1(run_dir, tracking_uri, version="v1"):
    run_dir = Path(run_dir)
    result = json.loads((run_dir / "result.json").read_text(encoding="utf-8"))
    metadata = json.loads((run_dir / f"elan_{version}_metadata.json").read_text(encoding="utf-8"))
    model_file = run_dir / f"elan_{version}.joblib"
    if result["status"] != "success" or sha256_of(model_file) != result["artifact"]["sha256"]:
        raise SystemExit("Saved model does not match its training result; retrain first")

    mlflow.set_tracking_uri(tracking_uri)
    experiment = mlflow.set_experiment(EXPERIMENT)
    examples = example_orders()
    local_predictions = ElanV1PyFunc()
    local_predictions.model = joblib.load(model_file)
    signature = infer_signature(examples, local_predictions.predict(None, examples))

    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    with mlflow.start_run(run_name=f"elan-{version}-base-{stamp}") as run:
        mlflow.set_tags({
            "student_id": "elan", "model_version": result["model_version"], "purpose": VERSIONS[version]["purpose"],
            "pbi": VERSIONS[version]["pbi"], "dataset_version": result["dataset_version"],
            "selection_reference": metadata["selection_reference"],
            "meets_recall_floor": str(result["meets_recall_floor"]).lower(),
            "final_test_opened": "false", "source_commit": git_commit(),
        })
        mlflow.log_params({
            "algorithm": metadata["algorithm"], "seed": metadata["seed"], "cv_folds": metadata["cv_folds"],
            "minimum_recall": metadata["minimum_recall"], "threshold": round(metadata["threshold"], 6),
            "threshold_rule": metadata["threshold_rule"],
            "features": ",".join(metadata["features"]["numeric"] + metadata["features"]["categorical"]),
            "train_rows": metadata["rows"]["train"], "selection_rows": metadata["rows"]["selection"],
            **{f"hgb_{k}": v for k, v in metadata["settings"].items()},
        })
        mlflow.log_metrics({f"selection_{k}": v for k, v in result["metrics"].items()})
        for fold in metadata["training_folds"]:
            mlflow.log_metrics({"train_fold_recall_at_threshold": fold["recall_at_chosen"],
                                "train_fold_precision_at_threshold": fold["precision_at_chosen"]},
                               step=fold["fold"])
        mlflow.log_artifact(str(model_file), artifact_path=f"{version}_files")
        mlflow.log_artifact(str(run_dir / "result.json"), artifact_path=f"{version}_files")
        mlflow.log_artifact(str(run_dir / f"elan_{version}_metadata.json"), artifact_path=f"{version}_files")
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as staging:
            info = mlflow.pyfunc.log_model(
                name="model", python_model=ElanV1PyFunc(), artifacts={"elan_v1": str(model_file)},
                code_paths=[stage_code(Path(staging))], signature=signature,
                input_example=examples.head(2),
                pip_requirements=["mlflow==3.18.0", "scikit-learn==1.9.1", "pandas==3.1.1",
                                  "numpy==2.5.5", "joblib==1.6.0"])
        run_id = run.info.run_id

    return {
        "logged_at": stamp, "tracking_uri": tracking_uri, "experiment_name": EXPERIMENT,
        "experiment_id": experiment.experiment_id, "run_id": run_id,
        "run_url": f"{tracking_uri.rstrip('/')}/#/experiments/{experiment.experiment_id}/runs/{run_id}",
        "model_id": info.model_id, "model_uri": f"models:/{info.model_id}",
        "joblib_artifact": f"{version}_files/elan_{version}.joblib", "joblib_sha256": result["artifact"]["sha256"],
        "selection_metrics": result["metrics"], "threshold": result["threshold"],
        "registered_model": None, "note": "not registered; registry is PBI-22 for the top two",
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--run-dir", type=Path, required=True)
    parser.add_argument("--tracking-uri", required=True)
    parser.add_argument("--receipt", type=Path, help="save the run ID and links here")
    parser.add_argument("--version", choices=sorted(VERSIONS), default="v1")
    args = parser.parse_args(argv)
    receipt = log_v1(args.run_dir, args.tracking_uri, args.version)
    if args.receipt:
        args.receipt.write_text(json.dumps(receipt, indent=2), encoding="utf-8")
    print(json.dumps(receipt, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

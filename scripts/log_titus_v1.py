"""Log Titus's trained V1 (PBI-20) or V2 (PBI-25, --version v2) to shared MLflow. Nothing is retrained.

The model is NOT registered: the registry is PBI-22, for the top two only.

    python -m scripts.log_titus_v1 --run-dir data/processed/models/titus_v1/run1
        --tracking-uri http://<server> --receipt docs/evidence/titus_v1_mlflow.json
"""

import argparse
import hashlib
import json
import shutil
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

for _stream in (sys.stdout, sys.stderr):   # MLflow prints an emoji; Windows consoles may not encode it
    _stream.reconfigure(encoding="utf-8", errors="replace")

import joblib
import mlflow
from mlflow.models import infer_signature

from src.ml.models import titus_v1, titus_v2
from src.ml.models.titus_v1 import sha256_of
from src.ml.models.titus_v1_mlflow import TitusV1PyFunc, probe_orders

EXPERIMENT = "spbuy-titus-models"      # team convention: spbuy-<student>-models
ROOT = Path(__file__).resolve().parents[1]
BUNDLED = ["src/ml/features.py", "src/ml/models/titus_v1_mlflow.py"]
SOURCES = ["src/ml/models/titus_v1.py", "scripts/titus_data.py", "scripts/train_titus_v1.py",
           "src/ml/features.py"]
VERSIONS = {"v1": (titus_v1, "PBI-19/PBI-20", "graded-v1"), "v2": (titus_v2, "PBI-25", "graded-v2")}
REQUIREMENTS = ["mlflow==3.18.0", "scikit-learn==1.9.1", "pandas==3.1.1", "numpy==2.5.5", "joblib==1.6.0"]


def source_hash(version):
    """One fingerprint of the training code, independent of Windows/Unix line endings."""
    digest = hashlib.sha256()
    for name in SOURCES + (["src/ml/models/titus_v2.py"] if version == "v2" else []):
        digest.update((ROOT / name).read_bytes().replace(b"\r\n", b"\n"))
    return digest.hexdigest()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--run-dir", type=Path, required=True)
    parser.add_argument("--tracking-uri", required=True)
    parser.add_argument("--receipt", type=Path, required=True)
    parser.add_argument("--comparison", type=Path, default=Path("docs/evidence/titus_v1_comparison.json"))
    parser.add_argument("--version", choices=sorted(VERSIONS), default="v1")
    args = parser.parse_args(argv)
    version = args.version
    module, pbi, purpose = VERSIONS[version]

    result = json.loads((args.run_dir / "result.json").read_text(encoding="utf-8"))
    metadata = json.loads((args.run_dir / module.METADATA_NAME).read_text(encoding="utf-8"))
    model_file = args.run_dir / module.ARTIFACT_NAME
    if result["status"] != "success" or sha256_of(model_file) != result["artifact"]["sha256"]:
        raise SystemExit("Saved model does not match its training result; retrain first")

    mlflow.set_tracking_uri(args.tracking_uri)
    experiment = mlflow.set_experiment(EXPERIMENT)
    examples = probe_orders()
    local = TitusV1PyFunc()
    local.saved = joblib.load(model_file)      # our own file, hash checked above
    expected = local.predict(None, examples)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")

    with mlflow.start_run(run_name=f"titus-{version}-base-{stamp}") as run:
        mlflow.set_tags({
            "student_id": "titus", "model_version": result["model_version"], "purpose": purpose,
            "pbi": pbi, "dataset_version": result["dataset_version"],
            "selection_reference": metadata["selection_reference"],
            "reference_sha256": metadata["reference_sha256"],
            "meets_recall_floor": str(result["meets_recall_floor"]).lower(),
            "final_test_opened": "false", "training_code_sha256": source_hash(version),
        })
        mlflow.log_params({
            "algorithm": metadata["algorithm"], "seed": metadata["seed"], "cv_folds": metadata["cv_folds"],
            "minimum_recall": metadata["minimum_recall"], "threshold": metadata["threshold"],
            "threshold_rule": metadata["threshold_rule"],
            "features": ",".join(metadata["features"]["numeric"] + metadata["features"]["categorical"]),
            "train_rows": metadata["rows"]["train"], "selection_rows": metadata["rows"]["selection"],
            "model_sha256": result["artifact"]["sha256"],
            **{f"mlp_{k}": str(v) for k, v in metadata["settings"].items()},
        })
        mlflow.log_metrics({f"selection_{k}": v for k, v in result["metrics"].items()})
        mlflow.log_metrics({f"train_oof_{k}": v for k, v in metadata["training_out_of_fold"].items()})
        for fold in metadata["training_folds"]:
            mlflow.log_metrics({"train_fold_recall": fold["recall"],
                                "train_fold_precision": fold["precision"]}, step=fold["fold"])
        for path in (model_file, args.run_dir / "result.json", args.run_dir / module.METADATA_NAME, args.comparison):
            mlflow.log_artifact(str(path), artifact_path=f"{version}_files")
        mlflow.log_dict({"fraud_score": expected["fraud_score"].tolist(),
                         "flag_for_review": expected["flag_for_review"].tolist()}, f"{version}_files/probe.json")
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as staging:
            for relative in BUNDLED:                   # only what loading needs
                target = Path(staging) / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(ROOT / relative, target)
            info = mlflow.pyfunc.log_model(
                name="model", python_model=TitusV1PyFunc(), artifacts={"titus_v1": str(model_file)},
                code_paths=[str(Path(staging) / "src")], signature=infer_signature(examples, expected),
                pip_requirements=REQUIREMENTS)
        run_id = run.info.run_id

    receipt = {
        "logged_at": stamp, "tracking_uri": args.tracking_uri, "experiment_name": EXPERIMENT,
        "experiment_id": experiment.experiment_id, "run_id": run_id,
        "run_url": f"{args.tracking_uri.rstrip('/')}/#/experiments/{experiment.experiment_id}/runs/{run_id}",
        "model_uri": f"models:/{info.model_id}", "model_artifact": f"{version}_files/{module.ARTIFACT_NAME}",
        "model_sha256": result["artifact"]["sha256"], "training_code_sha256": source_hash(version),
        "selection_metrics": result["metrics"], "threshold": result["threshold"],
        "registered_model": None, "note": "not registered; registry is PBI-22 for the top two",
    }
    args.receipt.parent.mkdir(parents=True, exist_ok=True)
    args.receipt.write_text(json.dumps(receipt, indent=2), encoding="utf-8")
    print(json.dumps(receipt, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

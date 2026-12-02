"""Retrieve Titus's V1 (PBI-20) or V2 (PBI-25, --version v2) by its original run ID and check it.

Needs only mlflow 3.18.0 (plus the model's pinned libraries): no repo code, data or AWS keys.
Another student runs, with the values from docs/titus_v1.md:

    python scripts/retrieve_titus_v1.py <tracking-uri> --run-id <RUN_ID> --sha256 <MODEL_SHA256>

Exit code 0 means every check passed.
"""

import argparse
import hashlib
import json
import sys
import tempfile
from pathlib import Path

for _stream in (sys.stdout, sys.stderr):
    _stream.reconfigure(encoding="utf-8", errors="replace")

import mlflow
import pandas as pd
from mlflow.tracking import MlflowClient

EXPECTED = {"v1": ("titus-mlp-v1", "MLPClassifier"),
            "v2": ("titus-mlp-ensemble-v2", "VotingClassifier(soft) of 5 MLPClassifier")}
# The same made-up rows as probe_orders() in src/ml/models/titus_v1_mlflow.py.
ORDERS = pd.DataFrame({
    "order_value": [3.5, 12.0, 48.9, 120.0, 7.25, 60.0],
    "num_items_ordered": [1.0, 2.0, 5.0, 1.0, float("nan"), 3.0],
    "payment_method": ["credit card", "payment on delivery", "online banking",
                       "paypal", "balance", "brand-new-wallet"],
    "collect_type": ["delivery", "pickup", "delivery", "delivery", "delivery", "pickup"],
    "country_code": ["MY", "PH", "TH", "BD", "PK", "MY"],
})


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("tracking_uri")
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--sha256", required=True, help="model file hash recorded in docs/titus_v1.md")
    parser.add_argument("--version", choices=sorted(EXPECTED), default="v1")
    args = parser.parse_args(argv)
    model_version, algorithm = EXPECTED[args.version]
    mlflow.set_tracking_uri(args.tracking_uri)
    client = MlflowClient()
    results = []

    def check(name, ok, detail=""):
        results.append(bool(ok))
        print(f"  [{'OK' if ok else 'FAIL'}] {name}" + (f" ({detail})" if detail else ""))

    print(f"mlflow {mlflow.__version__} -> {args.tracking_uri}")
    run = client.get_run(args.run_id)
    tags, params, metrics = run.data.tags, run.data.params, run.data.metrics
    check("run found by its original ID", run.info.status == "FINISHED", run.info.status)
    check("student and model tagged", tags.get("student_id") == "titus"
          and tags.get("model_version") == model_version)
    check("dataset version tagged", len(tags.get("dataset_version", "")) == 64)
    check("final test not opened", tags.get("final_test_opened") == "false")
    check("settings logged", params.get("algorithm") == algorithm
          and params.get("seed") == "42" and "threshold" in params)

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        local = Path(mlflow.artifacts.download_artifacts(run_id=args.run_id,
                                                         artifact_path=f"{args.version}_files", dst_path=folder))
        digest = hashlib.sha256((local / f"titus_{args.version}.joblib").read_bytes()).hexdigest()
        saved = json.loads((local / "result.json").read_text(encoding="utf-8"))
        probe = json.loads((local / "probe.json").read_text(encoding="utf-8"))
    check("model file has the recorded SHA-256", digest == args.sha256, digest[:12])
    check("logged metrics match result.json",
          all(abs(metrics[f"selection_{k}"] - v) < 1e-9 for k, v in saved["metrics"].items()),
          f"recall {metrics.get('selection_recall', 0):.4f}, precision {metrics.get('selection_precision', 0):.4f}")

    models = client.search_logged_models(experiment_ids=[run.info.experiment_id],
                                         filter_string=f"source_run_id = '{args.run_id}'")
    check("one logged model linked to the run", len(models) == 1)
    if models and digest == args.sha256:       # only load a model whose file is the recorded one
        out = mlflow.pyfunc.load_model(f"models:/{models[0].model_id}").predict(ORDERS)
        check("model loads without the repo and gives the same scores",
              all(abs(a - b) < 1e-6 for a, b in zip(out["fraud_score"], probe["fraud_score"])))
        check("same review flags", out["flag_for_review"].tolist() == probe["flag_for_review"],
              f"{int(out['flag_for_review'].sum())} of {len(ORDERS)} flagged")

    print("\nRESULT:", "PASS" if all(results) else "FAIL", f"({sum(results)}/{len(results)})")
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())

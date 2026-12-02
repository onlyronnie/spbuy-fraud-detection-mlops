"""Retrieve Elan's V1 or V2 by its original MLflow run ID and check it (PBI-20 #167, PBI-25 #187).

Needs only `mlflow` (3.18.0) and the tracking URI: no clone of the V1 branch, no data,
no AWS keys. A teammate runs this from their own laptop:

    python scripts/retrieve_elan_v1.py <tracking-uri> --run-id 49774918321f4ccaac14f2dd34d555bd
    python scripts/retrieve_elan_v1.py <tracking-uri> --run-id dbde01e5547749c3bcecf7d29432b3b4 --version v2

Exit code 0 = every check passed.
"""

import argparse
import hashlib
import sys
import tempfile

import mlflow
import pandas as pd
from mlflow.tracking import MlflowClient

EXPECTED_BY_VERSION = {
    "v1": {"model_version": "elan-hgb-v1", "selection_recall": 0.6070139899981009,
           "selection_precision": 0.29077842132395304, "selection_true_positives": 9589,
           "selection_false_positives": 23388,
           "joblib_sha256": "4363885aeb361bd2139c1f722dfa511f773877584a237268d14701d465a9d74d",
           "scores": [0.096939, 0.562186, 0.893177, 0.797754, 0.784446, 0.940819],
           "flags": [0, 0, 1, 1, 1, 1]},
    "v2": {"model_version": "elan-hgb-v2", "selection_recall": 0.6056213205038932,
           "selection_precision": 0.29100255505535955, "selection_true_positives": 9567,
           "selection_false_positives": 23309,
           "joblib_sha256": "a3f3e3e82cfade604c6d996aad4893809fbe47d80d1d128892fc0a2410f0f61a",
           "scores": [0.102605, 0.545554, 0.939275, 0.893233, 0.778646, 0.953032],
           "flags": [0, 0, 1, 1, 1, 1]},
}
# Made-up orders (no real IDs). Same rows as src/ml/models/elan_v1_mlflow.example_orders().
ORDERS = pd.DataFrame({
    "order_value": [3.5, 12.0, 48.9, 120.0, 7.25, 60.0],
    "num_items_ordered": [1.0, 2.0, 5.0, 1.0, None, 3.0],
    "payment_method": ["credit card", "cash", "credit card", "paypal", "cash", "brand-new-wallet"],
    "collect_type": ["delivery", "pickup", "pickup", "delivery", "delivery", "pickup"],
    "country_code": ["MY", "PH", "TH", "BD", "PK", "MY"],
})


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("tracking_uri")
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--version", choices=sorted(EXPECTED_BY_VERSION), default="v1")
    args = parser.parse_args(argv)
    EXPECTED = EXPECTED_BY_VERSION[args.version]

    mlflow.set_tracking_uri(args.tracking_uri)
    client = MlflowClient()
    checks = []

    def check(name, ok, detail=""):
        checks.append(ok)
        print(f"  [{'OK' if ok else 'FAIL'}] {name}" + (f" ({detail})" if detail else ""))

    print(f"mlflow {mlflow.__version__} -> {args.tracking_uri}")
    run = client.get_run(args.run_id)
    tags, params, metrics = run.data.tags, run.data.params, run.data.metrics
    check("run found by its original ID", run.info.status == "FINISHED", run.info.status)
    check("student and model identity tagged",
          tags.get("student_id") == "elan" and tags.get("model_version") == EXPECTED["model_version"])
    check("dataset version tagged", len(tags.get("dataset_version", "")) == 64)
    check("final test not opened", tags.get("final_test_opened") == "false")
    check("settings logged", params.get("algorithm") == "HistGradientBoostingClassifier"
          and params.get("seed") == "42" and "threshold" in params)
    check("selection metrics match", all(abs(metrics[k] - v) < 1e-9 for k, v in EXPECTED.items()
                                         if k.startswith("selection_")),
          f"recall {metrics.get('selection_recall', 0):.4f}, precision {metrics.get('selection_precision', 0):.4f}")

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        path = mlflow.artifacts.download_artifacts(run_id=args.run_id,
                                                   artifact_path=f"{args.version}_files/elan_{args.version}.joblib", dst_path=folder)
        with open(path, "rb") as handle:
            digest = hashlib.sha256(handle.read()).hexdigest()
    check("fitted model file downloads with the original SHA-256", digest == EXPECTED["joblib_sha256"],
          digest[:12])

    models = client.search_logged_models(experiment_ids=[run.info.experiment_id],
                                         filter_string=f"source_run_id = '{args.run_id}'")
    check("logged model linked to the run", len(models) == 1)
    if models:
        loaded = mlflow.pyfunc.load_model(f"models:/{models[0].model_id}")
        out = loaded.predict(ORDERS)
        scores_ok = all(abs(a - b) < 1e-6 for a, b in zip(out["fraud_score"].round(6), EXPECTED["scores"]))
        check("model loads without the repo and predicts the same scores", scores_ok)
        check("same review flags", list(out["flag_for_review"]) == EXPECTED["flags"],
              f"{int(out['flag_for_review'].sum())} of {len(ORDERS)} flagged")

    print("\nRESULT:", "PASS" if all(checks) else "FAIL", f"({sum(checks)}/{len(checks)})")
    return 0 if all(checks) else 1


if __name__ == "__main__":
    sys.exit(main())

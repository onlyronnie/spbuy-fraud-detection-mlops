"""PBI-14: end-to-end MLflow access test across two computers.

This is an INFRASTRUCTURE test with a disposable dummy model. It is not anyone's graded V1
(PBI-19/20): it uses its own experiment (`pbi14-access-test`) and registered model name
(`infra-test-dummy`), and every run is tagged purpose=infrastructure-test.

Computer A (writes):
    python deploy/mlflow/access_test.py log  <tracking_uri>
Computer B (reads what A wrote, using the run ID and version A printed):
    python deploy/mlflow/access_test.py read <tracking_uri> --run-id <RUN_ID> --version <N>

`log`  logs a run (params, metric, model file), registers the model as a new version, sets the
       alias `test-champion`, then reloads the model from the registry and checks it predicts.
`read` fetches the run, its metric/params and model file, loads the model by the run's logged-model ID, by
       version number and by alias, and checks all three give the same predictions.

Exit code 0 only if every check passes. The tracking URI defaults to MLFLOW_TRACKING_URI.
"""
import argparse
import getpass
import json
import os
import platform
import sys

for _s in (sys.stdout, sys.stderr):          # MLflow prints an emoji; default Windows console cannot encode it
    _s.reconfigure(encoding="utf-8", errors="replace")

import mlflow
import numpy as np
from mlflow.tracking import MlflowClient
from sklearn.linear_model import LogisticRegression

EXPERIMENT = "pbi14-access-test"
MODEL_NAME = "infra-test-dummy"
ALIAS = "test-champion"
SEED = 42
PROBE = np.array([[0.0, 0.0], [1.0, 1.0], [0.2, 0.9], [0.9, 0.1]])


def build_model():
    rng = np.random.RandomState(SEED)
    X = rng.rand(200, 2)
    y = (X[:, 0] + X[:, 1] > 1.0).astype(int)
    model = LogisticRegression(random_state=SEED).fit(X, y)
    return model, float(model.score(X, y))


def check(label, ok, detail=""):
    print(f"  [{'OK' if ok else 'FAIL'}] {label} {detail}".rstrip())
    return bool(ok)


def model_file_present(run_id):
    """MLflow 3.x stores a logged model as its own entry (not under the run's artifact list).
    Ask MLflow for the model's info through the run's logged-model ID: this reads the model's
    MLmodel file from the artifact store, so it proves the file exists (local disk or S3)."""
    run = MlflowClient().get_run(run_id)
    ids = [m.model_id for m in run.outputs.model_outputs]
    if not ids:
        return False
    return "sklearn" in mlflow.models.get_model_info(f"models:/{ids[0]}").flavors


def do_log(client):
    model, acc = build_model()
    who = f"{getpass.getuser()}@{platform.node()}"
    mlflow.set_experiment(EXPERIMENT)
    with mlflow.start_run(run_name=f"pbi14-{who}") as run:
        mlflow.set_tags({"purpose": "infrastructure-test", "pbi": "PBI-14", "written_by": who})
        mlflow.log_params({"model_type": "logistic_regression", "seed": SEED, "n_features": 2})
        mlflow.log_metric("train_accuracy", acc)
        info = mlflow.sklearn.log_model(model, name="model", registered_model_name=MODEL_NAME)
        run_id = run.info.run_id
    versions = client.search_model_versions(f"name='{MODEL_NAME}' and run_id='{run_id}'")
    version = max(int(v.version) for v in versions)
    client.set_registered_model_alias(MODEL_NAME, ALIAS, version)
    expected = model.predict(PROBE).tolist()

    ok = True
    print("Checks on this computer:")
    ok &= check("run has params, metric and model file",
                client.get_run(run_id).data.params["seed"] == str(SEED)
                and "train_accuracy" in client.get_run(run_id).data.metrics
                and model_file_present(run_id))
    loaded = mlflow.sklearn.load_model(f"models:/{MODEL_NAME}/{version}")
    ok &= check(f"registry version {version} loads and predicts", loaded.predict(PROBE).tolist() == expected)
    loaded = mlflow.sklearn.load_model(f"models:/{MODEL_NAME}@{ALIAS}")
    ok &= check(f"alias @{ALIAS} resolves to version {version}", loaded.predict(PROBE).tolist() == expected)

    result = {"tracking_uri": mlflow.get_tracking_uri(), "experiment": EXPERIMENT, "run_id": run_id,
              "model_name": MODEL_NAME, "version": version, "alias": ALIAS, "written_by": who,
              "model_uri_version": f"models:/{MODEL_NAME}/{version}", "model_uri_alias": f"models:/{MODEL_NAME}@{ALIAS}",
              "expected_predictions": expected}
    print("\nGive this to the other computer:\n" + json.dumps(result, indent=2))
    print(f"\nOn the other computer run:\n  python deploy/mlflow/access_test.py read {mlflow.get_tracking_uri()} --run-id {run_id} --version {version}")
    return ok


def do_read(client, run_id, version):
    model_ref, _ = build_model()                           # same seed -> same predictions as the writer
    expected = model_ref.predict(PROBE).tolist()
    run = client.get_run(run_id)
    ok = True
    print(f"Checks on this computer ({getpass.getuser()}@{platform.node()}), reading what '{run.data.tags.get('written_by', '?')}' wrote:")
    ok &= check("run found by its ID", run.info.run_id == run_id, f"(status {run.info.status})")
    ok &= check("params match", run.data.params.get("seed") == str(SEED) and run.data.params.get("model_type") == "logistic_regression")
    ok &= check("metric present", "train_accuracy" in run.data.metrics, f"(train_accuracy={run.data.metrics.get('train_accuracy')})")
    ok &= check("tagged as infrastructure test", run.data.tags.get("purpose") == "infrastructure-test")
    ok &= check("model file downloadable from the run", model_file_present(run_id))
    model_ids = [m.model_id for m in run.outputs.model_outputs]       # MLflow 3.x: a run's model is its own entry
    ok &= check("run has a logged model", bool(model_ids), "" if model_ids else "(no model entry on this run)")
    if model_ids:
        by_run = mlflow.sklearn.load_model(f"models:/{model_ids[0]}")
        ok &= check("model loads from the run's logged model and predicts", by_run.predict(PROBE).tolist() == expected)
    by_ver = mlflow.sklearn.load_model(f"models:/{MODEL_NAME}/{version}")
    ok &= check(f"registry version {version} loads and predicts", by_ver.predict(PROBE).tolist() == expected)
    mv = client.get_model_version(MODEL_NAME, str(version))
    ok &= check("registry version points at that run", mv.run_id == run_id)
    by_alias = mlflow.sklearn.load_model(f"models:/{MODEL_NAME}@{ALIAS}")
    ok &= check(f"alias @{ALIAS} loads and predicts", by_alias.predict(PROBE).tolist() == expected)
    return ok


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("mode", choices=["log", "read"])
    p.add_argument("tracking_uri", nargs="?", default=os.environ.get("MLFLOW_TRACKING_URI"))
    p.add_argument("--run-id")
    p.add_argument("--version", type=int)
    a = p.parse_args()
    if not a.tracking_uri:
        sys.exit("No tracking URI: pass it or set MLFLOW_TRACKING_URI")
    if a.mode == "read" and not (a.run_id and a.version):
        sys.exit("read mode needs --run-id and --version")
    mlflow.set_tracking_uri(a.tracking_uri)
    print(f"client mlflow {mlflow.__version__} -> {a.tracking_uri}")
    client = MlflowClient()
    ok = do_log(client) if a.mode == "log" else do_read(client, a.run_id, a.version)
    print("\nRESULT:", "PASS" if ok else "FAIL")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()

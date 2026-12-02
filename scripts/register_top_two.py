"""PBI-22 (#28, #172): register the two selected V1 candidates in the shared MLflow registry.

For each candidate approved in PBI-21 (#171) this script:
  1. finds the original run, checks it FINISHED, belongs to the right student and has the
     published selection metrics;
  2. finds the one logged model produced by that run and checks it is the approved one (pinned ID);
  3. registers that logged model under its own registered-model name (docs/model_registry.md)
     and tags the version with its exact source;
  4. loads it back BY VERSION and checks it returns the owner's published 0/1 flags on
     made-up orders (no real customers, no data split is read).

It creates no runs and sets no alias: @champion is PBI-23's job (scripts/promote_champion.py).
Safe to rerun: a version that already points at the same logged model is reused, not duplicated.

    python -m scripts.register_top_two <tracking-uri> --dry-run
    python -m scripts.register_top_two <tracking-uri> --evidence docs/evidence/pbi22_registration.json

Exit code 0 = every check passed.
"""

import argparse
import json
import numbers
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

MLFLOW_VERSION = "3.18.0"          # must match the shared server (docs/mlflow_access_tests.md)
REFERENCE = "base_selection_val_v1"
DECISION = "PBI-21 #171, docs/model_reviews.md"
ORIGINAL_SYS_PATH = list(sys.path)  # before any model adds its code folder

# Made-up orders, copied from each owner's published retrieval check.
ELAN_ORDERS = pd.DataFrame({        # = src/ml/models/elan_v1_mlflow.example_orders()
    "order_value": [3.5, 12.0, 48.9, 120.0, 7.25, 60.0],
    "num_items_ordered": [1.0, 2.0, 5.0, 1.0, None, 3.0],
    "payment_method": ["credit card", "cash", "credit card", "paypal", "cash", "brand-new-wallet"],
    "collect_type": ["delivery", "pickup", "pickup", "delivery", "delivery", "pickup"],
    "country_code": ["MY", "PH", "TH", "BD", "PK", "MY"],
})
SHAJESH_PROBE = pd.DataFrame({      # = scripts/retrieve_shajesh_v1.py probe
    "log_order_value": [0.0, float(np.log1p(10)), float(np.log1p(100))],
    "order_value_per_item": [0.0, 5.0, 100.0],
    "payment_method": ["cash"] * 3,
    "collect_type": ["delivery"] * 3,
    "country_code": ["MY"] * 3,
})

# Ranked by the PBI-18 protocol: recall >= 0.60 on the selection reference, then precision.
# Numbers are the published ones in docs/v1_comparison.md and the owners' evidence.
# fitted_artifact_sha256 is COPIED from each owner's published evidence into the version tag;
# this script does not download or re-hash the fitted file.
SHA_SOURCE = "copied from the owner's published evidence; not recomputed by this script"
CANDIDATES = [
    {
        "rank": 1, "name": "spbuy-fraud-elan-hgb", "candidate": "elan-hgb-v1", "student": "elan",
        "algorithm": "HistGradientBoostingClassifier", "source_pr": "#359",
        "run_id": "49774918321f4ccaac14f2dd34d555bd",
        "logged_model_id": "m-c5b2efd31bf9463ea503842c92752abb",
        "metric_keys": {"precision": "selection_precision", "recall": "selection_recall"},
        "precision": 0.29077842132395304, "recall": 0.6070139899981009,
        "threshold": 0.5743802276295468,
        "fitted_artifact_sha256": "4363885aeb361bd2139c1f722dfa511f773877584a237268d14701d465a9d74d",
        "probe": ELAN_ORDERS, "expected_flags": [0, 0, 1, 1, 1, 1],
    },
    {
        "rank": 2, "name": "spbuy-fraud-shajesh-tree", "candidate": "shajesh-tree-v1", "student": "shajesh",
        "algorithm": "DecisionTreeClassifier", "source_pr": "#365",
        "run_id": "98b706d480184199825fe1392e6c6dc4",
        "logged_model_id": "m-cfb311cebeb946cf967c13ac8d512e80",
        "metric_keys": {"precision": "precision", "recall": "recall"},
        "precision": 0.2772053279718522, "recall": 0.6284104576818383,
        "threshold": 0.6236695006325459,
        "fitted_artifact_sha256": "24467567fc407ddb3c3b5953f20bd6e3eb944027526f0b6c8121d749503b8982",
        "probe": SHAJESH_PROBE, "expected_flags": [0, 0, 1],
    },
]


class Checks:
    def __init__(self):
        self.results = []

    def __call__(self, name, ok, detail=""):
        self.results.append({"check": name, "ok": bool(ok), "detail": detail})
        print(f"  [{'OK' if ok else 'FAIL'}] {name}" + (f" ({detail})" if detail else ""))
        return bool(ok)

    @property
    def passed(self):
        return all(r["ok"] for r in self.results)


def flags_from(prediction):
    """Return the RAW review flags, unconverted.

    A tabular prediction must name its flag column `flag_for_review`; there is no fallback,
    so a score column can never be read as flags.
    """
    if isinstance(prediction, pd.DataFrame):
        if "flag_for_review" not in prediction.columns:
            raise ValueError("tabular prediction has no flag_for_review column")
        return prediction["flag_for_review"].tolist()
    return np.asarray(prediction).ravel().tolist()


def is_flag(value):
    """True only for a number that is exactly 0 or 1 (int, bool or 0.0/1.0). Rejects 0.2, 1.2, NaN, text."""
    return isinstance(value, numbers.Real) and float(value) in (0.0, 1.0)


def as_flags(values):
    """Validate the raw values BEFORE converting, so scores such as 0.9 cannot be truncated to flags."""
    bad = [value for value in values if not is_flag(value)]
    if bad:
        raise ValueError(f"predict() returned values that are not 0/1 flags: {bad[:5]}")
    return [int(value) for value in values]


def check_source(client, c, check):
    """Read-only checks on the original run and its logged model. Returns the logged model ID."""
    run = client.get_run(c["run_id"])
    check("original run found and FINISHED", run.info.status == "FINISHED", run.info.status)
    check("run belongs to the student", run.data.tags.get("student_id") == c["student"],
          run.data.tags.get("student_id", "no student tag"))
    metrics = run.data.metrics
    got_p = metrics.get(c["metric_keys"]["precision"])
    got_r = metrics.get(c["metric_keys"]["recall"])
    check("run has the published selection precision and recall",
          got_p is not None and got_r is not None
          and abs(got_p - c["precision"]) < 1e-9 and abs(got_r - c["recall"]) < 1e-9,
          f"precision {got_p}, recall {got_r}")
    models = client.search_logged_models(experiment_ids=[run.info.experiment_id],
                                         filter_string=f"source_run_id = '{c['run_id']}'")
    check("exactly one logged model comes from this run", len(models) == 1, f"{len(models)} found")
    found = models[0].model_id if len(models) == 1 else None
    check("it is the approved logged model", found == c["logged_model_id"],
          f"found {found}, approved {c['logged_model_id']}")
    return found if found == c["logged_model_id"] else None


def forget_bundled_code():
    """Each logged model carries its own copy of the repo's `src` code. Remove the code folders
    earlier loads added to sys.path and the cached `src` modules, so the next model imports
    its own code (or the repo's), not the previous model's copy."""
    sys.path[:] = ORIGINAL_SYS_PATH
    for name in list(sys.modules):
        if name == "src" or name.startswith("src."):
            del sys.modules[name]


def check_loads(uri, c, check, label):
    import mlflow
    forget_bundled_code()
    model = mlflow.pyfunc.load_model(uri)
    try:
        flags = as_flags(flags_from(model.predict(c["probe"])))
        ok, detail = True, str(flags)
    except ValueError as error:
        flags, ok, detail = None, False, str(error)
    check(f"loads {label} and predict() returns 0/1 flags", ok, detail)
    check(f"flags match the owner's published check ({label})", ok and flags == c["expected_flags"],
          f"expected {c['expected_flags']}")
    return flags


def find_existing_version(client, name, model_id, run_id):
    for version in client.search_model_versions(f"name = '{name}'"):
        if version.source == f"models:/{model_id}" and version.run_id == run_id:
            return version
    return None


def version_tags(c, model_id):
    return {
        "pbi": "PBI-22", "rank": str(c["rank"]), "candidate": c["candidate"], "student": c["student"],
        "algorithm": c["algorithm"], "source_run_id": c["run_id"], "logged_model_id": model_id,
        "source_pr": c["source_pr"], "fitted_artifact_sha256": c["fitted_artifact_sha256"],
        "selection_precision": repr(c["precision"]), "selection_recall": repr(c["recall"]),
        "threshold": repr(c["threshold"]), "reference": REFERENCE, "decision": DECISION,
    }


def register(client, c, model_id, check):
    import mlflow
    from mlflow.exceptions import MlflowException

    try:
        client.create_registered_model(
            c["name"],
            tags={"project": "spbuy-fraud", "student": c["student"], "algorithm": c["algorithm"]},
            description=(f"SP-buy fraud detection: {c['student']}'s {c['algorithm']} models. "
                         "Refer to a model by name + version, e.g. models:/" + c["name"] + "/1."))
        print(f"  created registered model {c['name']}")
    except MlflowException as error:
        if "RESOURCE_ALREADY_EXISTS" not in str(error) and "already exists" not in str(error):
            raise

    existing = find_existing_version(client, c["name"], model_id, c["run_id"])
    if existing:
        print(f"  reusing version {existing.version}: it already points at this logged model")
        version = existing
    else:
        version = mlflow.register_model(f"models:/{model_id}", c["name"],
                                        tags=version_tags(c, model_id), await_registration_for=300)
    for key, value in version_tags(c, model_id).items():      # also refreshes tags on a reused version
        client.set_model_version_tag(c["name"], version.version, key, value)
    client.update_model_version(c["name"], version.version,
                                description=f"Rank {c['rank']} V1 candidate {c['candidate']} "
                                            f"(run {c['run_id']}, {c['source_pr']}). {DECISION}.")

    current = client.get_model_version(c["name"], version.version)
    check("version is READY", current.status == "READY", current.status)
    check("version points at the original run and logged model",
          current.run_id == c["run_id"] and current.source == f"models:/{model_id}",
          f"run {current.run_id}, source {current.source}")
    return str(current.version)


def markdown(rows):
    lines = ["| Rank | Full reference | Candidate | Student | Source run | Logged model | Flags on made-up orders |",
             "| --- | --- | --- | --- | --- | --- | --- |"]
    for r in rows:
        lines.append(f"| {r['rank']} | `{r['reference']}` | `{r['candidate']}` | {r['student']} | "
                     f"`{r['run_id']}` | `{r['logged_model_id']}` | {r['flags']} |")
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("tracking_uri")
    parser.add_argument("--dry-run", action="store_true",
                        help="run every read and load check, register nothing")
    parser.add_argument("--evidence", type=Path, help="write a JSON record (no server address in it)")
    args = parser.parse_args(argv)

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")       # MLflow prints emoji; Windows consoles crash on them
    os.environ.setdefault("MLFLOW_HTTP_REQUEST_TIMEOUT", "30")
    os.environ.setdefault("MLFLOW_HTTP_REQUEST_MAX_RETRIES", "1")

    import mlflow
    from mlflow.tracking import MlflowClient

    if mlflow.__version__ != MLFLOW_VERSION:
        print(f"Stopped: mlflow {mlflow.__version__} installed, the shared server needs {MLFLOW_VERSION}.")
        return 2
    mlflow.set_tracking_uri(args.tracking_uri)
    client = MlflowClient()
    print(f"mlflow {mlflow.__version__} | {'DRY RUN, nothing is registered' if args.dry_run else 'REGISTERING'}")

    # Phase 1: check BOTH sources before writing anything.
    checks = Checks()
    sources = {}
    for c in CANDIDATES:
        print(f"\n[{c['rank']}] {c['candidate']} -> {c['name']}")
        model_id = check_source(client, c, checks)
        if model_id:
            check_loads(f"models:/{model_id}", c, checks, "from its logged model")
        sources[c["name"]] = model_id
    if not checks.passed:
        print("\nRESULT: FAIL before registering. Nothing was changed.")
        return 1
    if args.dry_run:
        print(f"\nRESULT: PASS ({len(checks.results)} checks). Dry run: nothing was registered.")
        return 0

    # Phase 2: register, then load back by name + version.
    rows = []
    for c in CANDIDATES:
        print(f"\n[{c['rank']}] registering {c['candidate']} as {c['name']}")
        model_id = sources[c["name"]]
        version = register(client, c, model_id, checks)
        reference = f"models:/{c['name']}/{version}"
        flags = check_loads(reference, c, checks, "by name + version")
        rows.append({"rank": c["rank"], "name": c["name"], "version": version, "reference": reference,
                     "candidate": c["candidate"], "student": c["student"], "algorithm": c["algorithm"],
                     "source_pr": c["source_pr"], "run_id": c["run_id"], "logged_model_id": model_id,
                     "fitted_artifact_sha256": c["fitted_artifact_sha256"],
                     "fitted_artifact_sha256_source": SHA_SOURCE,
                     "selection_precision": c["precision"], "selection_recall": c["recall"],
                     "threshold": c["threshold"], "flags": flags})

    result = "PASS" if checks.passed else "FAIL"
    print(f"\nRESULT: {result} ({sum(r['ok'] for r in checks.results)}/{len(checks.results)} checks)")
    print("\nPaste into docs/model_registry.md, section 4:\n")
    print(markdown(rows))

    if args.evidence:
        record = {"pbi": "PBI-22", "issues": ["#28", "#172"], "decision": DECISION,
                  "registered_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                  "mlflow_version": mlflow.__version__, "reference": REFERENCE,
                  "aliases_set": "none (PBI-23 sets @champion)", "result": result,
                  "candidates": rows, "checks": checks.results}
        args.evidence.parent.mkdir(parents=True, exist_ok=True)
        args.evidence.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
        print(f"\nEvidence written to {args.evidence}")
    return 0 if checks.passed else 1


if __name__ == "__main__":
    sys.exit(main())

"""PBI-19 (Veron): V1 fraud model, logistic regression, behind the PBI-33a training contract.

What it does, in order:
  1. validate the request (PBI-33a validate_request): approved protocol, no shared orders or
     customers between training and selection, both classes present
  2. build the five PBI-06 inputs with build_features() (deterministic, nothing fitted)
  3. pick the decision threshold from out-of-fold predictions on TRAINING only
     (5 customer-grouped folds, PBI-18): highest precision with recall >= the floor (0.60)
  4. fit the pipeline on all training rows, score base_selection_val_v1 once with that threshold
  5. save the fitted pipeline TOGETHER WITH its threshold (ThresholdedModel), so predict() on the
     saved file gives exactly the reported decisions, and return the contract result

Everything learned (imputation medians, scaling, one-hot categories, coefficients) is fitted
inside the Pipeline on training rows only. The final test is never read.

Run on the base split (from the repo root):
    python -m src.ml.models.veron_v1 --data-dir data/raw ^
        --reference-dir data/processed/evaluation_review_veron --artifact-dir artifacts/veron_v1/run1
"""
import argparse
import hashlib
import json
import logging
import sys
import time
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import sklearn
from sklearn.base import BaseEstimator, ClassifierMixin
from sklearn.compose import ColumnTransformer
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import confusion_matrix, precision_recall_curve
from sklearn.model_selection import GroupKFold, cross_val_predict
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import FunctionTransformer, OneHotEncoder, StandardScaler

from src.data.clean import clean_batch, load_batch
from src.data.join import join_labelled_orders
from src.ml.features import CATEGORICAL_FEATURE_COLUMNS, FEATURE_COLUMNS, build_features
from src.ml.training_contract import (CONTRACT_VERSION, ContractError, TrainingRequest,
                                      failure_result, validate_request, validate_result)

STUDENT_ID = "veron"
MODEL_VERSION = "veron-v1-logreg"
ARTIFACT_NAME = "veron_v1_pipeline.joblib"
CONFIG_PATH = Path("config/model_evaluation.json")
IDENTITY = ["country_code", "order_id", "customer_id"]
SETTINGS = {"C": 1.0, "class_weight": "balanced", "solver": "lbfgs", "max_iter": 1000}
log = logging.getLogger("spbuy.models.veron_v1")


class ThresholdedModel(BaseEstimator, ClassifierMixin):
    """A fitted pipeline together with the decision threshold chosen on the training folds.

    predict() flags an order when its fraud probability is >= threshold, so anyone who loads the
    saved file (ETL runner, champion load test, MLflow) gets exactly the reported decisions.
    A plain Pipeline's predict() would use 0.5 instead. predict_proba() gives the raw scores.
    named_steps passes through to the pipeline, so code that inspects its steps keeps working.
    """

    def __init__(self, pipeline=None, threshold=0.5):
        self.pipeline = pipeline
        self.threshold = threshold

    def fit(self, X, y):
        self.pipeline.fit(X, y)          # the threshold stays as chosen on the training folds
        return self

    def predict_proba(self, X):
        return self.pipeline.predict_proba(X)

    def predict(self, X):
        return (self.predict_proba(X)[:, 1] >= self.threshold).astype(int)

    @property
    def classes_(self):
        return self.pipeline.classes_

    @property
    def named_steps(self):
        return self.pipeline.named_steps


def build_pipeline(seed):
    """Preprocessing + model. Every step is fitted on whatever rows .fit() receives, so
    in cross-validation each fold refits its own medians, scaling and categories."""
    amount = Pipeline([
        ("impute", SimpleImputer(strategy="median", add_indicator=True)),
        ("scale", StandardScaler()),
    ])
    # Value per item is very skewed (one expensive item vs many cheap ones). log1p keeps
    # extreme baskets from dominating the scaled feature; it is a fixed formula, not fitted.
    per_item = Pipeline([
        ("log", FunctionTransformer(np.log1p, feature_names_out="one-to-one")),
        ("impute", SimpleImputer(strategy="median", add_indicator=True)),
        ("scale", StandardScaler()),
    ])
    categories = Pipeline([
        ("impute", SimpleImputer(strategy="constant", fill_value="missing")),
        ("encode", OneHotEncoder(handle_unknown="ignore")),
    ])
    prepare = ColumnTransformer([
        ("amount", amount, ["log_order_value"]),
        ("per_item", per_item, ["order_value_per_item"]),
        ("categories", categories, list(CATEGORICAL_FEATURE_COLUMNS)),
    ])
    model = LogisticRegression(random_state=seed, **SETTINGS)
    return Pipeline([("prepare", prepare), ("model", model)])


def customer_groups(frame):
    """One group label per (country_code, customer_id), so folds never split a customer."""
    return (frame["country_code"].astype(str) + "|" + frame["customer_id"].astype(str)).to_numpy()


def choose_threshold(y, scores, floor):
    """Highest precision among thresholds whose recall is at least the floor.
    Ties: higher recall, then the higher threshold (fewer flags)."""
    precision, recall, thresholds = precision_recall_curve(y, scores)
    table = pd.DataFrame({"threshold": thresholds, "precision": precision[:-1], "recall": recall[:-1]})
    eligible = table[table["recall"] >= floor]
    if eligible.empty:
        raise ContractError("No threshold reaches the recall floor on training folds")
    best = eligible.sort_values(["precision", "recall", "threshold"], ascending=False).iloc[0]
    return float(best["threshold"]), float(best["precision"]), float(best["recall"])


def score(y, flagged):
    """Fraud-class metrics at labels [0, 1]. No flagged orders gives precision 0, not an error."""
    tn, fp, fn, tp = (int(v) for v in confusion_matrix(y, flagged, labels=[0, 1]).ravel())
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {"precision": precision, "recall": recall, "f1": f1,
            "true_negatives": tn, "false_positives": fp, "false_negatives": fn, "true_positives": tp,
            "support_fraud": tp + fn, "support_total": tn + fp + fn + tp,
            "flagged_rate": (tp + fp) / (tn + fp + fn + tp)}


def sha256_of(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def train(request: TrainingRequest) -> dict:
    """PBI-33a entry point. Returns the contract's JSON-serializable result dict."""
    started = time.perf_counter()
    try:
        validate_request(request)
    except ContractError:
        return failure_result(request, "INVALID_REQUEST")
    artifact = request.artifact_dir / ARTIFACT_NAME
    if artifact.exists():
        return failure_result(request, "ARTIFACT_EXISTS")    # never overwrite earlier evidence

    config = request.evaluation_config
    floor = float(config["minimum_recall"])
    folds = int(config.get("cv_folds", 5))
    try:
        x_train = build_features(request.train)[list(FEATURE_COLUMNS)]
        y_train = request.train["is_fraud"].astype(int).to_numpy()
        x_select = build_features(request.selection)[list(FEATURE_COLUMNS)]
        y_select = request.selection["is_fraud"].astype(int).to_numpy()

        # Threshold from training only: each fold's model never saw that fold's customers.
        out_of_fold = cross_val_predict(build_pipeline(request.seed), x_train, y_train,
                                        groups=customer_groups(request.train),
                                        cv=GroupKFold(n_splits=folds), method="predict_proba")[:, 1]
        threshold, cv_precision, cv_recall = choose_threshold(y_train, out_of_fold, floor)

        pipeline = build_pipeline(request.seed).fit(x_train, y_train)
        metrics = score(y_select, pipeline.predict_proba(x_select)[:, 1] >= threshold)
    except ContractError:
        return failure_result(request, "THRESHOLD_NOT_FOUND")
    except Exception:                       # no raw exception text in the result (contract)
        log.exception("V1 training failed")
        return failure_result(request, "TRAINING_FAILED")

    request.artifact_dir.mkdir(parents=True, exist_ok=True)
    joblib.dump(ThresholdedModel(pipeline, threshold), artifact)
    model = pipeline.named_steps["model"]
    result = {
        "contract_version": CONTRACT_VERSION, "student_id": request.student_id,
        "model_version": request.model_version, "dataset_version": request.dataset_version,
        "status": "success", "metrics": metrics,
        "artifact": {"path": str(artifact), "sha256": sha256_of(artifact)},
        "error": None, "demonstration": request.demonstration,
        "details": {
            "model": "LogisticRegression", "settings": SETTINGS, "seed": request.seed,
            "features": list(FEATURE_COLUMNS),
            "encoded_columns": len(pipeline.named_steps["prepare"].get_feature_names_out()),
            "threshold": threshold, "threshold_rule": f"max precision with recall >= {floor} on "
                                                      f"{folds} customer-grouped training folds",
            "cv_precision": cv_precision, "cv_recall": cv_recall,
            "protocol_version": config.get("protocol_version"),
            "selection_reference": config.get("selection_reference"),
            "reference_sha256": config.get("reference_sha256"),
            "train_rows": int(len(y_train)), "train_fraud": int(y_train.sum()),
            "converged": bool(model.n_iter_[0] < SETTINGS["max_iter"]),
            "sklearn": sklearn.__version__, "elapsed_seconds": round(time.perf_counter() - started, 1),
        },
    }
    try:
        validate_result(result)            # same check the runner applies, caught here first
    except ContractError:
        log.exception("V1 result does not follow the training contract")
        return failure_result(request, "INVALID_RESULT")
    return result


# ---------- runner: build the request from the approved base references ----------

def base_dataset_version(data_dir):
    """Same formula as scripts/prepare_evaluation_references.py (PBI-18)."""
    hashes = {name: sha256_of(Path(data_dir) / f"{name}_base.csv")
              for name in ("customers", "orders", "labels")}
    return hashlib.sha256(json.dumps(hashes, sort_keys=True).encode()).hexdigest()


def load_partition(labelled, reference_dir, reference_id, expected_sha):
    """Rows of one approved reference. Stops if the file is not the approved one or if
    any listed order is missing from the data."""
    path = Path(reference_dir) / f"candidate_{reference_id}.csv"
    if sha256_of(path) != expected_sha:
        raise ContractError(f"{path.name} does not match the approved hash")
    members = pd.read_csv(path, dtype="string", keep_default_na=False)
    part = labelled.merge(members[IDENTITY], on=IDENTITY, how="inner", validate="one_to_one")
    if len(part) != len(members):
        raise ContractError(f"{reference_id}: {len(members) - len(part)} listed orders not in the data")
    return part


def build_request(data_dir, reference_dir, artifact_dir, config_path=CONFIG_PATH):
    config = json.loads(Path(config_path).read_text(encoding="utf-8"))
    version = base_dataset_version(data_dir)
    if version != config["dataset_version"]:
        raise ContractError("Base CSVs differ from the approved dataset_version")
    cleaned = clean_batch(load_batch(data_dir, "base"))
    labelled = join_labelled_orders(cleaned.customers, cleaned.orders, cleaned.labels).data
    files = config["reference_files"]
    train_part = load_partition(labelled, reference_dir, "base_train_v1",
                                files["candidate_base_train_v1.csv"])
    selection_id = config["selection_reference"]
    selection_part = load_partition(labelled, reference_dir, selection_id,
                                    files[f"candidate_{selection_id}.csv"])
    return TrainingRequest(student_id=STUDENT_ID, model_version=MODEL_VERSION, train=train_part,
                           selection=selection_part, evaluation_config=config, seed=int(config["seed"]),
                           dataset_version=version, artifact_dir=Path(artifact_dir))


def main(argv=None):
    parser = argparse.ArgumentParser(description="Train Veron's V1 on the approved base references (PBI-19).")
    parser.add_argument("--data-dir", default="data/raw", help="folder with the three *_base.csv files")
    parser.add_argument("--reference-dir", required=True, help="folder with candidate_base_*.csv (PBI-18)")
    parser.add_argument("--artifact-dir", required=True, help="new, Git-ignored folder, e.g. artifacts/veron_v1/run1")
    parser.add_argument("--config", default=str(CONFIG_PATH))
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    try:
        request = build_request(args.data_dir, args.reference_dir, args.artifact_dir, args.config)
    except ContractError as error:
        log.error("Request not built: %s", error)
        return 1
    result = train(request)
    print(json.dumps(result, indent=2))
    if result["status"] == "success":
        (request.artifact_dir / "result.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
        return 0
    return 1


if __name__ == "__main__":
    # Run main() from the module under its real name. Otherwise `python -m` runs this file as
    # "__main__" and the saved file would point to __main__.ThresholdedModel, which no other
    # program (MLflow logger, ETL, a teammate) can load.
    from src.ml.models import veron_v1 as _module
    sys.exit(_module.main())

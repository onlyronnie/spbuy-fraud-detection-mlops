"""PBI-19 (Elan, #160/#161): V1 fraud model behind the shared training contract (PBI-33a).

Model: histogram gradient boosting on the five PBI-06 order-review inputs.

Why this model (details and evidence: docs/elan_v1.md):
  * 11% fraud      -> class_weight="balanced" so fraud is not ignored
  * 3 categories + 2 numbers -> native categorical splits, no one-hot needed
  * missing values -> handled natively by the trees; nothing is imputed
  * repeated customers -> every fold is grouped by (country_code, customer_id)

Decision threshold (chosen on TRAINING data only):
  Five customer-grouped folds inside the training split give out-of-fold scores.
  In each fold, take the highest threshold that still reaches the team recall floor.
  V1 uses the LOWEST of those five thresholds, so every fold reaches the floor.
  This guards against landing just under 0.60 on new customers, without looking at
  the selection split. The selection split is scored exactly once, after fitting.

The final-test split is never read here.
"""

import hashlib
import json
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.metrics import confusion_matrix, f1_score, precision_score, recall_score
from sklearn.model_selection import GroupKFold
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OrdinalEncoder

from src.ml.features import CATEGORICAL_FEATURE_COLUMNS, NUMERIC_FEATURE_COLUMNS, build_features
from src.ml.training_contract import (CONTRACT_VERSION, ContractError, failure_result,
                                      validate_request, validate_result)

STUDENT_ID = "elan"
MODEL_VERSION = "elan-hgb-v1"
ARTIFACT_NAME = "elan_v1.joblib"
CV_FOLDS = 5
NUMERIC = list(NUMERIC_FEATURE_COLUMNS)
CATEGORICAL = list(CATEGORICAL_FEATURE_COLUMNS)

# Fixed before any selection result is seen. Library defaults, except:
# class_weight (imbalance) and early_stopping=False (its internal split is not customer-grouped).
SETTINGS = {
    "learning_rate": 0.1,
    "max_iter": 200,
    "max_leaf_nodes": 31,
    "min_samples_leaf": 20,
    "l2_regularization": 0.0,
    "class_weight": "balanced",
    "early_stopping": False,
}


class ElanV1Model:
    """Fitted pipeline plus its training-only threshold. predict() returns 0/1 fraud flags."""

    def __init__(self, pipeline, threshold, metadata):
        self.pipeline = pipeline
        self.threshold = float(threshold)
        self.metadata = metadata

    def fraud_scores(self, orders):
        return self.pipeline.predict_proba(build_features(orders))[:, 1]

    def predict(self, orders):
        return (self.fraud_scores(orders) >= self.threshold).astype(int)


def make_pipeline(seed, settings=None):
    """Unfitted pipeline. Category codes are learned inside each fit only (never on holdouts).

    settings defaults to V1's SETTINGS; V2 (elan_v2.py) passes its own.
    """
    encode = ColumnTransformer(
        [("categories", OrdinalEncoder(handle_unknown="use_encoded_value", unknown_value=np.nan,
                                       encoded_missing_value=np.nan), CATEGORICAL),
         ("numbers", "passthrough", NUMERIC)],
        verbose_feature_names_out=False)
    model = HistGradientBoostingClassifier(
        categorical_features=list(range(len(CATEGORICAL))), random_state=seed,
        **(SETTINGS if settings is None else settings))
    return Pipeline([("encode", encode), ("model", model)])


def customer_groups(frame):
    return frame["country_code"].astype(str) + "|" + frame["customer_id"].astype(str)


def out_of_fold_scores(frame, seed, make=make_pipeline, folds=CV_FOLDS):
    """Fraud scores for every training row from a model that never saw that row's customer.

    Returns (scores, fold_number per row). Each fold must contain both classes.
    """
    features, labels = build_features(frame), frame["is_fraud"].astype(int).to_numpy()
    scores = np.full(len(frame), np.nan)
    fold_of_row = np.zeros(len(frame), dtype=int)
    for fold, (fit_rows, score_rows) in enumerate(
            GroupKFold(n_splits=folds).split(features, labels, customer_groups(frame)), start=1):
        if len(set(labels[fit_rows])) < 2 or len(set(labels[score_rows])) < 2:
            raise ContractError(f"Fold {fold} lacks one class")
        fitted = make(seed).fit(features.iloc[fit_rows], labels[fit_rows])
        scores[score_rows] = fitted.predict_proba(features.iloc[score_rows])[:, 1]
        fold_of_row[score_rows] = fold
    return scores, fold_of_row


def highest_threshold_for_recall(labels, scores, floor):
    """Largest threshold t with recall(scores >= t) >= floor."""
    fraud_scores = np.sort(scores[labels == 1])[::-1]
    needed = int(np.ceil(floor * len(fraud_scores)))
    return float(fraud_scores[needed - 1])


def choose_threshold(labels, scores, fold_of_row, floor):
    """Worst-fold rule: the lowest per-fold threshold, so every fold reaches the floor."""
    per_fold = []
    for fold in sorted(set(fold_of_row)):
        rows = fold_of_row == fold
        t = highest_threshold_for_recall(labels[rows], scores[rows], floor)
        flagged = scores[rows] >= t
        per_fold.append({"fold": int(fold), "threshold": t,
                         "recall": float(recall_score(labels[rows], flagged)),
                         "precision": float(precision_score(labels[rows], flagged, zero_division=0))})
    threshold = min(f["threshold"] for f in per_fold)
    for f in per_fold:
        rows = fold_of_row == f["fold"]
        flagged = scores[rows] >= threshold
        f["recall_at_chosen"] = float(recall_score(labels[rows], flagged))
        f["precision_at_chosen"] = float(precision_score(labels[rows], flagged, zero_division=0))
    return threshold, per_fold


def fraud_metrics(labels, flagged):
    tn, fp, fn, tp = confusion_matrix(labels, flagged, labels=[0, 1]).ravel()
    return {"precision": float(precision_score(labels, flagged, zero_division=0)),
            "recall": float(recall_score(labels, flagged, zero_division=0)),
            "f1": float(f1_score(labels, flagged, zero_division=0)),
            "false_positives": int(fp), "true_positives": int(tp),
            "false_negatives": int(fn), "true_negatives": int(tn)}


def sha256_of(path):
    with open(path, "rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def train(request):
    """Shared contract entry point. Returns a validated success or failure result dict."""
    return fit_and_score(request, model_version=MODEL_VERSION, settings=SETTINGS,
                         artifact_name=ARTIFACT_NAME, metadata_name="elan_v1_metadata.json")


def fit_and_score(request, *, model_version, settings, artifact_name, metadata_name):
    """The V1 procedure with a given design. V1 and V2 differ only in model_version/settings."""
    try:
        validate_request(request)
    except ContractError:
        return failure_result(request, "INVALID_REQUEST")
    try:
        floor = float(request.evaluation_config["minimum_recall"])
        folds = int(request.evaluation_config.get("cv_folds", CV_FOLDS))
        train_labels = request.train["is_fraud"].astype(int).to_numpy()

        make = lambda seed: make_pipeline(seed, settings)
        scores, fold_of_row = out_of_fold_scores(request.train, request.seed, make=make, folds=folds)
        threshold, per_fold = choose_threshold(train_labels, scores, fold_of_row, floor)

        pipeline = make_pipeline(request.seed, settings).fit(build_features(request.train), train_labels)
        selection_labels = request.selection["is_fraud"].astype(int).to_numpy()
        selection_scores = pipeline.predict_proba(build_features(request.selection))[:, 1]
        metrics = fraud_metrics(selection_labels, selection_scores >= threshold)   # the one selection use

        metadata = {
            "student_id": STUDENT_ID, "model_version": model_version,
            "algorithm": "HistGradientBoostingClassifier", "settings": settings,
            "features": {"numeric": NUMERIC, "categorical": CATEGORICAL},
            "seed": request.seed, "cv_folds": folds, "minimum_recall": floor,
            "threshold": threshold, "threshold_rule": "lowest per-fold threshold reaching the floor",
            "training_folds": per_fold, "dataset_version": request.dataset_version,
            "selection_reference": request.evaluation_config.get("selection_reference"),
            "rows": {"train": len(request.train), "selection": len(request.selection)},
            "contract_version": CONTRACT_VERSION,
        }
        request.artifact_dir.mkdir(parents=True, exist_ok=True)
        path = request.artifact_dir / artifact_name
        joblib.dump(ElanV1Model(pipeline, threshold, metadata), path)
        (request.artifact_dir / metadata_name).write_text(
            json.dumps({**metadata, "selection_metrics": metrics}, indent=2), encoding="utf-8")

        result = {"contract_version": CONTRACT_VERSION, "student_id": request.student_id,
                  "model_version": request.model_version, "dataset_version": request.dataset_version,
                  "status": "success", "metrics": metrics,
                  "artifact": {"path": str(path), "sha256": sha256_of(path)},
                  "error": None, "demonstration": request.demonstration,
                  "threshold": threshold, "meets_recall_floor": metrics["recall"] >= floor}
        validate_result(result)
        return result
    except ContractError:
        return failure_result(request, "TRAINING_DATA_INVALID")
    except Exception:
        # Any other error (pandas, scikit-learn, disk) becomes a structured failure, never a
        # raw exception: the contract result must not carry rows, paths or messages.
        return failure_result(request, "TRAINING_FAILED")

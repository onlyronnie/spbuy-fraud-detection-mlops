"""PBI-19 (Titus): V1 fraud model behind the shared training contract (PBI-33a).

Model: a small neural network (multi-layer perceptron) on the five PBI-06 order-review inputs.
It was chosen on TRAINING folds only (scripts/compare_titus_v1.py, docs/titus_v1.md).

Preprocessing is fitted inside the pipeline, so it only ever learns from training rows:
  numbers     median imputation, then standard scaling (neural networks need similar scales)
  categories  missing becomes its own value, then one-hot; unseen values become all zeros

Decision threshold (training data only):
  Five customer-grouped folds give a score for every training row from a model that never
  saw that customer. V1 takes the highest threshold whose recall on those scores is at least
  the team floor plus a 0.01 safety margin. The margin is fixed before any selection result.

The final-test split is never read here.
"""

import hashlib
import json

import joblib
import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.impute import SimpleImputer
from sklearn.metrics import (average_precision_score, confusion_matrix, f1_score,
                             precision_score, recall_score)
from sklearn.model_selection import GroupKFold
from sklearn.neural_network import MLPClassifier
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

from src.ml.features import CATEGORICAL_FEATURE_COLUMNS, NUMERIC_FEATURE_COLUMNS, build_features
from src.ml.models.titus_model import ThresholdedModel
from src.ml.training_contract import (CONTRACT_VERSION, ContractError, failure_result,
                                      validate_request, validate_result)

STUDENT_ID = "titus"
MODEL_VERSION = "titus-mlp-v1"
ALGORITHM = "MLPClassifier"
ARTIFACT_NAME = "titus_v1.joblib"
METADATA_NAME = "titus_v1_metadata.json"
RECALL_MARGIN = 0.01
CV_FOLDS = 5
NUMERIC = list(NUMERIC_FEATURE_COLUMNS)
CATEGORICAL = list(CATEGORICAL_FEATURE_COLUMNS)

# Fixed before any selection result. early_stopping stays off because scikit-learn's internal
# validation split is not grouped by customer.
SETTINGS = {
    "hidden_layer_sizes": (32, 16),
    "activation": "relu",
    "solver": "adam",
    "alpha": 1e-4,
    "batch_size": 2048,
    "learning_rate_init": 3e-3,
    "max_iter": 15,
    "early_stopping": False,
    "tol": 0.0,
    "n_iter_no_change": 15,
}


def make_preprocessor():
    numbers = Pipeline([("impute", SimpleImputer(strategy="median")), ("scale", StandardScaler())])
    categories = Pipeline([("impute", SimpleImputer(strategy="constant", fill_value="(missing)")),
                           ("encode", OneHotEncoder(handle_unknown="ignore", sparse_output=False))])
    return ColumnTransformer([("numbers", numbers, NUMERIC), ("categories", categories, CATEGORICAL)])


def make_pipeline(seed):
    """Unfitted preprocessing + neural network."""
    return Pipeline([("prepare", make_preprocessor()),
                     ("model", MLPClassifier(random_state=seed, **SETTINGS))])


def customer_groups(frame):
    """One integer per (country_code, customer_id). Integers, because GroupKFold on hundreds of
    thousands of text groups takes hours."""
    names = frame["country_code"].astype(str) + "|" + frame["customer_id"].astype(str)
    return pd.factorize(names)[0]


def _fit_and_score(make, seed, features, labels, fit_rows, score_rows):
    fitted = make(seed).fit(features.iloc[fit_rows], labels[fit_rows])
    return fitted.predict_proba(features.iloc[score_rows])[:, 1]


def out_of_fold_scores(frame, seed, make=make_pipeline, folds=CV_FOLDS, n_jobs=1):
    """Score every training row with a model that never saw that row's customer.

    The folds are independent and every model has a fixed random_state, so fitting them in parallel
    (n_jobs > 1) gives the same scores as one after another, only sooner. n_jobs is a budget the CALLER
    sets (default 1 = no extra processes); it is never raised here."""
    features, labels = build_features(frame), frame["is_fraud"].astype(int).to_numpy()
    scores, fold_of_row = np.full(len(frame), np.nan), np.zeros(len(frame), dtype=int)
    splitter = GroupKFold(n_splits=folds, shuffle=True, random_state=seed)
    splits = list(splitter.split(features, labels, customer_groups(frame)))
    for fold, (fit_rows, score_rows) in enumerate(splits, start=1):
        if len(set(labels[fit_rows])) < 2 or len(set(labels[score_rows])) < 2:
            raise ContractError(f"Fold {fold} lacks one class")
    # One native thread per worker, so n_jobs workers use n_jobs threads in total (not n_jobs x BLAS threads).
    with joblib.parallel_config(backend="loky", inner_max_num_threads=1):
        results = joblib.Parallel(n_jobs=n_jobs)(
            joblib.delayed(_fit_and_score)(make, seed, features, labels, fit_rows, score_rows)
            for fit_rows, score_rows in splits)
    for fold, ((_, score_rows), fold_scores) in enumerate(zip(splits, results), start=1):
        scores[score_rows] = fold_scores
        fold_of_row[score_rows] = fold
    return scores, fold_of_row


def threshold_for_recall(labels, scores, target):
    """Highest threshold t such that recall of (scores >= t) is at least target."""
    fraud_scores = np.sort(scores[labels == 1])[::-1]
    needed = int(np.ceil(target * len(fraud_scores)))
    return float(fraud_scores[needed - 1])


def fraud_metrics(labels, scores, threshold):
    flagged = scores >= threshold
    tn, fp, fn, tp = confusion_matrix(labels, flagged, labels=[0, 1]).ravel()
    return {"precision": float(precision_score(labels, flagged, zero_division=0)),
            "recall": float(recall_score(labels, flagged, zero_division=0)),
            "f1": float(f1_score(labels, flagged, zero_division=0)),
            "pr_auc": float(average_precision_score(labels, scores)),
            "flagged_rate": float(flagged.mean()),
            "true_negatives": int(tn), "false_positives": int(fp),
            "false_negatives": int(fn), "true_positives": int(tp)}


def sha256_of(path):
    with open(path, "rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def train(request):
    """Shared contract entry point: returns a validated success or failure result."""
    try:
        validate_request(request)
    except ContractError:
        return failure_result(request, "INVALID_REQUEST")
    if (request.artifact_dir / ARTIFACT_NAME).exists():
        return failure_result(request, "ARTIFACT_EXISTS")
    try:
        floor = float(request.evaluation_config["minimum_recall"])
        folds = int(request.evaluation_config.get("cv_folds", CV_FOLDS))
        target = min(floor + RECALL_MARGIN, 1.0)
        labels = request.train["is_fraud"].astype(int).to_numpy()

        scores, fold_of_row = out_of_fold_scores(request.train, request.seed, folds=folds)
        threshold = threshold_for_recall(labels, scores, target)
        per_fold = [{"fold": int(f), **fraud_metrics(labels[fold_of_row == f],
                                                     scores[fold_of_row == f], threshold)}
                    for f in range(1, folds + 1)]

        pipeline = make_pipeline(request.seed).fit(build_features(request.train), labels)
        selection_labels = request.selection["is_fraud"].astype(int).to_numpy()
        selection_scores = pipeline.predict_proba(build_features(request.selection))[:, 1]
        metrics = fraud_metrics(selection_labels, selection_scores, threshold)   # one selection use

        metadata = {
            "student_id": STUDENT_ID, "model_version": MODEL_VERSION, "algorithm": ALGORITHM,
            "settings": {k: list(v) if isinstance(v, tuple) else v for k, v in SETTINGS.items()},
            "features": {"numeric": NUMERIC, "categorical": CATEGORICAL},
            "seed": request.seed, "cv_folds": folds, "minimum_recall": floor,
            "threshold": threshold, "threshold_target_recall": target,
            "threshold_rule": "highest out-of-fold threshold reaching floor + 0.01 on training data",
            "training_out_of_fold": fraud_metrics(labels, scores, threshold),
            "training_folds": per_fold,
            "dataset_version": request.dataset_version,
            "reference_sha256": request.evaluation_config.get("reference_sha256"),
            "selection_reference": request.evaluation_config.get("selection_reference"),
            "rows": {"train": len(request.train), "selection": len(request.selection)},
            "contract_version": CONTRACT_VERSION,
        }
        request.artifact_dir.mkdir(parents=True, exist_ok=True)
        path = request.artifact_dir / ARTIFACT_NAME
        # The artifact is the model itself (predict() applies the saved threshold), as the runner requires.
        joblib.dump(ThresholdedModel(pipeline, threshold, MODEL_VERSION), path)
        (request.artifact_dir / METADATA_NAME).write_text(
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
        # The contract forbids raw exceptions (they can carry rows or paths).
        return failure_result(request, "TRAINING_FAILED")

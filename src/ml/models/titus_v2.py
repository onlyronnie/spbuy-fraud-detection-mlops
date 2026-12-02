"""PBI-25 (Titus): V2 fraud model, the average of five neural networks.

Why (docs/model_diagnostics/titus.md): refitting V1 with different seeds moves recall across the
0.60 floor. V2 changes one thing, the training strategy: five V1 networks (seeds 42 to 46) are
averaged. Inputs, preprocessing, network settings, folds, recall target and threshold rule are V1's.
The threshold comes from out-of-fold scores of the same five-network average.

The final-test split is never read here.
"""

import json

import joblib
from sklearn.ensemble import VotingClassifier
from sklearn.neural_network import MLPClassifier
from sklearn.pipeline import Pipeline

from src.ml.features import build_features
from src.ml.models import titus_v1
from src.ml.models.titus_model import ThresholdedModel
from src.ml.training_contract import (CONTRACT_VERSION, ContractError, failure_result,
                                      validate_request, validate_result)

STUDENT_ID = "titus"
MODEL_VERSION = "titus-mlp-ensemble-v2"
ALGORITHM = "VotingClassifier(soft) of 5 MLPClassifier"
ARTIFACT_NAME = "titus_v2.joblib"
METADATA_NAME = "titus_v2_metadata.json"
MEMBERS = 5
WORKERS_KEY = "model_workers"   # explicit per-task worker budget in evaluation_config; default 1 = serial


def make_pipeline(seed):
    """Unfitted V1 preprocessing followed by the average of five V1 networks."""
    networks = [(f"mlp{seed + i}", MLPClassifier(random_state=seed + i, **titus_v1.SETTINGS))
                for i in range(MEMBERS)]
    return Pipeline([("prepare", titus_v1.make_preprocessor()),
                     ("model", VotingClassifier(networks, voting="soft"))])


def fit_final(features, labels, seed, workers):
    """Fit ordered ensemble members within the fold pool's existing reservation."""
    pipeline = make_pipeline(seed)
    if workers == 1:
        return pipeline.fit(features, labels)
    voter = pipeline.named_steps["model"]
    voter.set_params(n_jobs=min(MEMBERS, workers))
    with joblib.parallel_config(backend="loky", inner_max_num_threads=1):
        pipeline.fit(features, labels)
    voter.set_params(n_jobs=None)
    return pipeline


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
        folds = int(request.evaluation_config.get("cv_folds", titus_v1.CV_FOLDS))
        target = min(floor + titus_v1.RECALL_MARGIN, 1.0)
        labels = request.train["is_fraud"].astype(int).to_numpy()

        workers = request.evaluation_config.get(WORKERS_KEY, 1)
        if isinstance(workers, bool) or not isinstance(workers, int) or workers < 1:
            raise ContractError("model_workers must be a positive whole number")
        scores, fold_of_row = titus_v1.out_of_fold_scores(request.train, request.seed,
                                                          make=make_pipeline, folds=folds,
                                                          n_jobs=min(folds, workers))
        threshold = titus_v1.threshold_for_recall(labels, scores, target)
        per_fold = [{"fold": int(f), **titus_v1.fraud_metrics(labels[fold_of_row == f],
                                                              scores[fold_of_row == f], threshold)}
                    for f in range(1, folds + 1)]

        features = build_features(request.train)
        pipeline = fit_final(features, labels, request.seed, workers)
        # Second judging rule from PBI-24: does the threshold hold for the saved model itself?
        refit = titus_v1.fraud_metrics(labels, pipeline.predict_proba(features)[:, 1], threshold)
        selection_labels = request.selection["is_fraud"].astype(int).to_numpy()
        selection_scores = pipeline.predict_proba(build_features(request.selection))[:, 1]
        metrics = titus_v1.fraud_metrics(selection_labels, selection_scores, threshold)  # one use

        metadata = {
            "student_id": STUDENT_ID, "model_version": MODEL_VERSION, "algorithm": ALGORITHM,
            "settings": {**{k: list(v) if isinstance(v, tuple) else v for k, v in titus_v1.SETTINGS.items()},
                         "members": MEMBERS,
                         "member_seeds": [request.seed + i for i in range(MEMBERS)]},
            "features": {"numeric": titus_v1.NUMERIC, "categorical": titus_v1.CATEGORICAL},
            "seed": request.seed, "cv_folds": folds, "minimum_recall": floor,
            "threshold": threshold, "threshold_target_recall": target,
            "threshold_rule": "highest out-of-fold threshold reaching floor + 0.01 on training data",
            "training_out_of_fold": titus_v1.fraud_metrics(labels, scores, threshold),
            "training_folds": per_fold, "refit_on_training": refit,
            "dataset_version": request.dataset_version,
            "reference_sha256": request.evaluation_config.get("reference_sha256"),
            "selection_reference": request.evaluation_config.get("selection_reference"),
            "rows": {"train": len(request.train), "selection": len(request.selection)},
            "contract_version": CONTRACT_VERSION,
        }
        request.artifact_dir.mkdir(parents=True, exist_ok=True)
        path = request.artifact_dir / ARTIFACT_NAME
        joblib.dump(ThresholdedModel(pipeline, threshold, MODEL_VERSION), path)
        (request.artifact_dir / METADATA_NAME).write_text(
            json.dumps({**metadata, "selection_metrics": metrics}, indent=2), encoding="utf-8")

        result = {"contract_version": CONTRACT_VERSION, "student_id": request.student_id,
                  "model_version": request.model_version, "dataset_version": request.dataset_version,
                  "status": "success", "metrics": metrics,
                  "artifact": {"path": str(path), "sha256": titus_v1.sha256_of(path)},
                  "error": None, "demonstration": request.demonstration,
                  "threshold": threshold, "meets_recall_floor": metrics["recall"] >= floor}
        validate_result(result)
        return result
    except ContractError:
        return failure_result(request, "TRAINING_DATA_INVALID")
    except Exception:
        return failure_result(request, "TRAINING_FAILED")

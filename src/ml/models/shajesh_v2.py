"""Shajesh V2 bounded Random Forest, provisionally stacked on the #365 tree."""

import hashlib
import json
import re
import time

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestClassifier
from sklearn.model_selection import GroupKFold

from src.ml.features import FEATURE_COLUMNS, build_features
from src.ml.models.shajesh_v1 import ThresholdModel, choose_threshold, make_pipeline, metrics_for
from src.ml.training_contract import CONTRACT_VERSION, ContractError, failure_result, validate_request, validate_result


MODEL_VERSION = 'shajesh-forest-v2'
BASELINE = 'shajesh-tree-v1'
TREE_COUNTS = (8, 16)
FOREST_SETTINGS = dict(criterion='gini', max_depth=6, min_samples_leaf=200,
                       min_samples_split=400, class_weight='balanced',
                       max_features='sqrt', bootstrap=True, n_jobs=1)
DECISION_LINK = re.compile(
    r'https://github\.com/onlyronnie/ST1519-CA1-SPBuy/issues/171#issuecomment-[0-9]+')


def baseline_decision(config):
    """Check the caller supplied a decision pointer. Human review verifies its content."""
    decision = config.get('shajesh_v1_decision')
    if (isinstance(decision, dict) and decision.get('model_version') == BASELINE
            and DECISION_LINK.fullmatch(str(decision.get('evidence_url', '')))):
        return decision
    return None


def forest_pipeline(seed, n_estimators):
    # Keep the individually assessed V1 source and fitted artifacts unchanged.
    return make_pipeline(seed).set_params(model=RandomForestClassifier(
        n_estimators=n_estimators, random_state=seed, **FOREST_SETTINGS))


def fit_training(frame, seed, folds, minimum_recall):
    """Choose forest size and threshold from training-only grouped OOF predictions."""
    if type(folds) is not int or folds < 2:
        raise ValueError('At least two customer-grouped folds required')
    started = time.perf_counter()
    features = build_features(frame)
    labels = frame.is_fraud.to_numpy()
    if set(labels) != {0, 1}:
        raise ValueError('Training requires both binary classes')
    groups, _ = pd.factorize(pd.MultiIndex.from_frame(frame[['country_code', 'customer_id']]), sort=True)
    splits = list(GroupKFold(n_splits=folds, shuffle=True, random_state=seed).split(features, labels, groups))
    for fitting, heldout in splits:
        if set(labels[fitting]) != {0, 1} or set(labels[heldout]) != {0, 1}:
            raise ValueError('Each train and held-out fold requires both classes')
        if np.intersect1d(groups[fitting], groups[heldout]).size:
            raise ValueError('Customer overlap in training folds')

    candidates = []
    for size in TREE_COUNTS:
        candidate_started = time.perf_counter()
        scores = np.full(len(labels), np.nan)
        fold_records = []
        for fold, (fitting, heldout) in enumerate(splits, start=1):
            tick = time.perf_counter()
            learner = forest_pipeline(seed, size).fit(features.iloc[fitting], labels[fitting])
            positive = list(learner.classes_).index(1)
            scores[heldout] = learner.predict_proba(features.iloc[heldout])[:, positive]
            fold_records.append({'fold': fold, 'fit_rows': len(fitting), 'heldout_rows': len(heldout),
                                 'seconds': round(time.perf_counter() - tick, 6)})
        if not np.isfinite(scores).all():
            raise ValueError('Incomplete out-of-fold scores')
        threshold = choose_threshold(labels, scores, minimum_recall)
        flags = scores >= threshold
        countries = features.country_code
        by_country = {}
        for country in ('MY', 'PH', 'BD', 'PK'):
            mask = countries.eq(country).to_numpy()
            if mask.any():
                by_country[country] = metrics_for(labels[mask], flags[mask])
        candidates.append({'n_estimators': size, 'threshold': threshold,
                           'metrics': metrics_for(labels, flags), 'by_country': by_country,
                           'folds': fold_records, 'seconds': round(time.perf_counter() - candidate_started, 6)})

    chosen = max(candidates, key=lambda result: (result['metrics']['precision'], -result['n_estimators']))
    tick = time.perf_counter()
    pipeline = forest_pipeline(seed, chosen['n_estimators']).fit(features, labels)
    model = ThresholdModel(pipeline, chosen['threshold'])
    return model, {'parameters': {**FOREST_SETTINGS, 'algorithm': 'RandomForestClassifier', 'seed': seed,
                                'n_estimators': chosen['n_estimators'], 'threshold': chosen['threshold'],
                                'threshold_source': 'training_grouped_out_of_fold', 'cv_folds': folds,
                                'minimum_recall': minimum_recall, 'features': list(FEATURE_COLUMNS)},
                   'training_rows': len(labels), 'candidates': candidates,
                   'refit_seconds': round(time.perf_counter() - tick, 6),
                   'training_seconds': round(time.perf_counter() - started, 6)}


def train(request):
    """Fit and score an authorized selection request through the shared contract."""
    started = time.perf_counter()
    if request.student_id != 'shajesh' or request.model_version != MODEL_VERSION or request.demonstration:
        return failure_result(request, 'INVALID_REQUEST')
    config = request.evaluation_config
    if not isinstance(config, dict) or not baseline_decision(config):
        return failure_result(request, 'BASELINE_DECISION_PENDING')
    try:
        validate_request(request)
        if config.get('group_by_customer') is not True or request.seed != config.get('seed'):
            raise ContractError('Approved grouping and seed are required')
    except ContractError:
        return failure_result(request, 'INVALID_REQUEST')
    output = request.artifact_dir
    if output.exists():
        return failure_result(request, 'ARTIFACT_DIRECTORY_EXISTS')
    try:
        model, report = fit_training(request.train, request.seed, config['cv_folds'], config['minimum_recall'])
        tick = time.perf_counter()
        flags = model.predict(build_features(request.selection))
        metrics = metrics_for(request.selection.is_fraud, flags)
        report['selection_seconds'] = round(time.perf_counter() - tick, 6)
    except (ValueError, KeyError):
        return failure_result(request, 'TRAINING_DATA_INVALID')

    artifact = output / 'pipeline.joblib'
    try:
        output.mkdir(parents=True, exist_ok=False)
        joblib.dump(model, artifact)
        with artifact.open('rb') as handle:
            digest = hashlib.file_digest(handle, 'sha256').hexdigest()
        result = {'contract_version': CONTRACT_VERSION, 'student_id': request.student_id,
                  'model_version': MODEL_VERSION, 'dataset_version': request.dataset_version,
                  'status': 'success', 'metrics': metrics, 'artifact': {'path': str(artifact), 'sha256': digest},
                  'error': None, 'demonstration': False, **report,
                  'selection_rows': len(flags), 'baseline_decision': baseline_decision(config),
                  'selection_reference': config['selection_reference'],
                  'reference_dataset_version': config.get('dataset_version'),
                  'reference_sha256': config.get('reference_sha256'),
                  'protocol_version': config.get('protocol_version'),
                  'seconds': round(time.perf_counter() - started, 6)}
        validate_result(result)
        (output / 'result.json').write_text(json.dumps(result, indent=2, allow_nan=False), encoding='utf-8')
    except FileExistsError:
        return failure_result(request, 'ARTIFACT_DIRECTORY_EXISTS')
    except (OSError, ContractError):
        return failure_result(request, 'ARTIFACT_OR_RESULT_FAILED')
    return result

"""Shajesh's V1: a bounded Decision Tree baseline, grouped training-only threshold CV.

No final-test input, infrastructure mutation or automatic champion promotion.
"""

import hashlib
import json
from pathlib import Path
import sys
import time

import joblib
import numpy as np
import pandas as pd
import sklearn
from sklearn.base import BaseEstimator, ClassifierMixin
from sklearn.compose import ColumnTransformer
from sklearn.impute import SimpleImputer
from sklearn.tree import DecisionTreeClassifier
from sklearn.metrics import confusion_matrix, precision_recall_curve, precision_score, recall_score, f1_score
from sklearn.model_selection import GroupKFold
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder

from src.ml.features import build_features, FEATURE_COLUMNS, NUMERIC_FEATURE_COLUMNS, CATEGORICAL_FEATURE_COLUMNS
from src.ml.training_contract import CONTRACT_VERSION, ContractError, validate_request, validate_result, failure_result


class ThresholdModel(ClassifierMixin, BaseEstimator):
    """Retain the chosen training-CV threshold in the reloadable artifact."""

    def __init__(self, pipeline, threshold):
        self.pipeline = pipeline
        self.threshold = threshold

    @property
    def classes_(self):
        return self.pipeline.classes_

    def predict_proba(self, X):
        return self.pipeline.predict_proba(X)

    def predict(self, X):
        positive = list(self.classes_).index(1)
        return (self.predict_proba(X)[:, positive] >= self.threshold).astype(int)


def make_pipeline(seed):
    numeric = Pipeline([('impute', SimpleImputer(strategy='median', keep_empty_features=True))])
    category = Pipeline([('impute', SimpleImputer(strategy='most_frequent', keep_empty_features=True)),
                         ('encode', OneHotEncoder(handle_unknown='ignore'))])
    prep = ColumnTransformer([('numeric', numeric, list(NUMERIC_FEATURE_COLUMNS)),
                              ('category', category, list(CATEGORICAL_FEATURE_COLUMNS))])
    return Pipeline([('preprocess', prep), ('model', DecisionTreeClassifier(
        criterion='gini', max_depth=6, min_samples_leaf=200, min_samples_split=400,
        class_weight='balanced', random_state=seed))])


def choose_threshold(truth, scores, minimum_recall):
    precision, recall, thresholds = precision_recall_curve(truth, scores)
    eligible = np.flatnonzero(recall[:-1] >= minimum_recall)
    if not len(eligible):
        raise ValueError('No training-CV threshold satisfies the recall policy')
    # Stable tie break: precision, recall, then the highest threshold.
    best = max(eligible, key=lambda i: (precision[i], recall[i], thresholds[i]))
    return float(thresholds[best])


def metrics_for(truth, predictions):
    tn, fp, fn, tp = map(int, confusion_matrix(truth, predictions, labels=[0, 1]).ravel())
    return {'precision': float(precision_score(truth, predictions, zero_division=0)),
            'recall': float(recall_score(truth, predictions, zero_division=0)),
            'f1': float(f1_score(truth, predictions, zero_division=0)),
            'true_negatives': tn, 'false_positives': fp, 'false_negatives': fn, 'true_positives': tp}


def train(request):
    """Fit only the approved training partition; selection is evaluation-only."""
    started = time.perf_counter()
    try:
        validate_request(request)
        if request.student_id != 'shajesh' or request.demonstration or request.model_version != 'shajesh-tree-v1':
            raise ContractError('This entry point is for non-demo Shajesh V1 only')
        folds = request.evaluation_config.get('cv_folds', 5)
        if isinstance(folds, bool) or not isinstance(folds, int) or folds < 2:
            raise ContractError('At least two grouped training folds required')
    except ContractError:
        return failure_result(request, 'INVALID_REQUEST')
    output = request.artifact_dir
    if output.exists():
        return failure_result(request, 'ARTIFACT_DIRECTORY_EXISTS')
    features = build_features(request.train)
    labels = request.train.is_fraud.to_numpy(dtype=int)
    groups, _ = pd.factorize(pd.MultiIndex.from_frame(
        request.train[['country_code', 'customer_id']]), sort=True)
    if len(set(groups)) < folds:
        return failure_result(request, 'INSUFFICIENT_CUSTOMER_GROUPS')
    splitter = GroupKFold(n_splits=folds, shuffle=True, random_state=request.seed)
    scores = np.full(len(labels), np.nan)
    fold_evidence = []
    try:
        for fold, (fitting, heldout) in enumerate(splitter.split(features, labels, groups)):
            fold_started = time.perf_counter()
            if set(labels[fitting]) != {0, 1} or set(labels[heldout]) != {0, 1}:
                return failure_result(request, 'FOLD_CLASS_SUPPORT')
            if set(groups[fitting]) & set(groups[heldout]):
                return failure_result(request, 'FOLD_GROUP_OVERLAP')
            learner = make_pipeline(request.seed)
            learner.fit(features.iloc[fitting], labels[fitting])
            positive = list(learner.classes_).index(1)
            scores[heldout] = learner.predict_proba(features.iloc[heldout])[:, positive]
            fold_evidence.append({'fold': fold, 'fit_rows': len(fitting), 'heldout_rows': len(heldout),
                                  'customer_overlap': 0,
                                  'seconds': round(time.perf_counter() - fold_started, 3)})
            print(f'Training-only grouped fold {fold + 1}/{folds} complete', file=sys.stderr, flush=True)
        if not np.isfinite(scores).all():
            return failure_result(request, 'INCOMPLETE_OOF_PREDICTIONS')
        threshold = choose_threshold(labels, scores, request.evaluation_config['minimum_recall'])
        pipeline = make_pipeline(request.seed).fit(features, labels)
    except ValueError:
        return failure_result(request, 'TRAINING_ERROR')

    model = ThresholdModel(pipeline, threshold)
    selection_features = build_features(request.selection)
    predictions = model.predict(selection_features)
    metrics = metrics_for(request.selection.is_fraud, predictions)
    params = {'algorithm': 'DecisionTreeClassifier', 'criterion': 'gini',
              'max_depth': 6, 'min_samples_leaf': 200, 'min_samples_split': 400,
              'class_weight': 'balanced', 'seed': request.seed,
              'threshold': threshold, 'threshold_source': 'training_grouped_out_of_fold',
              'cv_folds': folds, 'features': list(FEATURE_COLUMNS),
              'cv_strategy': 'GroupKFold(shuffle=True); both classes verified per fold',
              'selection_reference': request.evaluation_config['selection_reference'],
              'protocol_version': request.evaluation_config.get('protocol_version'),
              'reference_sha256': request.evaluation_config.get('reference_sha256'),
              'reference_dataset_version': request.evaluation_config.get('dataset_version'),
              'sklearn_version': sklearn.__version__}
    output.mkdir(parents=True, exist_ok=False)
    artifact = output / 'pipeline.joblib'
    joblib.dump(model, artifact)
    result = {'contract_version': CONTRACT_VERSION, 'student_id': request.student_id,
              'model_version': request.model_version, 'dataset_version': request.dataset_version,
              'status': 'success', 'metrics': metrics,
              'artifact': {'path': str(artifact), 'sha256': hashlib.sha256(artifact.read_bytes()).hexdigest()},
              'error': None, 'demonstration': False, 'parameters': params,
              'training_rows': len(labels), 'selection_rows': len(predictions),
              'selection_meets_recall_floor': metrics['recall'] >= request.evaluation_config['minimum_recall'],
              'training_oof_metrics': metrics_for(labels, scores >= threshold),
              'fitted_tree': {'depth': int(pipeline['model'].get_depth()), 'leaves': int(pipeline['model'].get_n_leaves())},
              'folds': fold_evidence, 'seconds': round(time.perf_counter() - started, 3)}
    validate_result(result)
    # Private per-order predictions support later diagnostics; never upload these rows to Git/MLflow.
    private = request.selection[['country_code', 'order_id', 'is_fraud']].copy()
    private['prediction'] = predictions
    private['fraud_probability'] = model.predict_proba(selection_features)[:, list(model.classes_).index(1)]
    private.to_csv(output / 'selection_predictions.csv', index=False)
    (output / 'result.json').write_text(json.dumps(result, indent=2, allow_nan=False), encoding='utf-8')
    return result

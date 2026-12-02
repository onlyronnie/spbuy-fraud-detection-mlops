"""Synthetic shared-interface demonstration for #222, NOT a student V1."""

import argparse
import hashlib
import json
from pathlib import Path

import joblib
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.dummy import DummyClassifier
from sklearn.impute import SimpleImputer
from sklearn.metrics import confusion_matrix, precision_score, recall_score, f1_score
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

from src.ml.features import build_features, NUMERIC_FEATURE_COLUMNS, CATEGORICAL_FEATURE_COLUMNS
from src.ml.training_contract import (TrainingRequest, CONTRACT_VERSION, ContractError,
                                      validate_request, validate_result, failure_result)


def example_request(output_dir):
    def rows(start, count):
        return pd.DataFrame({'country_code': ['MY'] * count,
            'order_id': [f'demo-order-{i}' for i in range(start, start + count)],
            'customer_id': [f'demo-customer-{i}' for i in range(start, start + count)],
            'order_value': [None if i % 4 == 0 else float(i) for i in range(count)],
            'num_items_ordered': [2] * count, 'payment_method': ['cash'] * count,
            'collect_type': ['delivery'] * count, 'is_fraud': [i % 2 for i in range(count)]})
    return TrainingRequest('shared-demo', 'dummy-v1', rows(0, 12), rows(100, 6),
        {'status': 'demonstration_only', 'selection_reference': 'synthetic-selection',
         'minimum_recall': 0.60, 'group_by_customer': True}, 42,
        'synthetic-contract-demo-v1', Path(output_dir), demonstration=True)


def run_demo(request, force_failure=False):
    try:
        validate_request(request)
    except ContractError:
        return failure_result(request, 'INVALID_REQUEST')
    if force_failure:
        return failure_result(request, 'DEMONSTRATION_FAILURE')
    numeric = Pipeline([('impute', SimpleImputer(strategy='median', keep_empty_features=True)),
                        ('scale', StandardScaler())])
    categorical = Pipeline([('impute', SimpleImputer(strategy='most_frequent', keep_empty_features=True)),
                           ('encode', OneHotEncoder(handle_unknown='ignore'))])
    prep = ColumnTransformer([('numeric', numeric, list(NUMERIC_FEATURE_COLUMNS)),
                              ('category', categorical, list(CATEGORICAL_FEATURE_COLUMNS))])
    pipeline = Pipeline([('preprocess', prep),
                         ('model', DummyClassifier(strategy='prior', random_state=request.seed))])
    pipeline.fit(build_features(request.train), request.train.is_fraud)
    truth = request.selection.is_fraud
    predictions = pipeline.predict(build_features(request.selection))
    tn, fp, fn, tp = map(int, confusion_matrix(truth, predictions, labels=[0, 1]).ravel())
    path = request.artifact_dir / 'dummy_pipeline.joblib'
    if path.exists():
        return failure_result(request, 'ARTIFACT_EXISTS')
    path.parent.mkdir(parents=True, exist_ok=True)
    joblib.dump(pipeline, path)
    result = {'contract_version': CONTRACT_VERSION, 'student_id': request.student_id,
        'model_version': request.model_version, 'dataset_version': request.dataset_version,
        'status': 'success', 'metrics': {
            'precision': float(precision_score(truth, predictions, zero_division=0)),
            'recall': float(recall_score(truth, predictions, zero_division=0)),
            'f1': float(f1_score(truth, predictions, zero_division=0)),
            'false_positives': fp, 'true_positives': tp,
            'false_negatives': fn, 'true_negatives': tn},
        'artifact': {'path': str(path), 'sha256': hashlib.sha256(path.read_bytes()).hexdigest()},
        'error': None, 'demonstration': True}
    validate_result(result)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--artifact-dir', type=Path, required=True)
    parser.add_argument('--fail', action='store_true')
    args = parser.parse_args()
    result = run_demo(example_request(args.artifact_dir), args.fail)
    validate_result(result)
    print(json.dumps(result, indent=2, allow_nan=False))
    return 0 if result['status'] == 'success' else 1


if __name__ == '__main__':
    raise SystemExit(main())

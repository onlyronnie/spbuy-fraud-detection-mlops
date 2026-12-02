"""Summarise saved selection predictions; keep identifying error examples private."""

import argparse
import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd

from scripts.log_shajesh_v1 import validated_result
from src.ml.models.shajesh_v1 import metrics_for


def diagnose(result_path, output_dir):
    result, _ = validated_result(result_path)
    predictions_path = result_path.parent / 'selection_predictions.csv'
    frame = pd.read_csv(predictions_path, dtype={'country_code': 'string', 'order_id': 'string'})
    required = {'country_code', 'order_id', 'is_fraud', 'prediction', 'fraud_probability'}
    if not required.issubset(frame.columns) or frame[list(required)].isna().any().any():
        raise ValueError('Complete selection predictions required')
    if frame.duplicated(['country_code', 'order_id']).any():
        raise ValueError('Duplicate selection order keys')
    if not frame.is_fraud.isin([0, 1]).all() or not frame.prediction.isin([0, 1]).all():
        raise ValueError('Binary truth and predictions required')
    if not np.isfinite(frame.fraud_probability).all() or not frame.fraud_probability.between(0, 1).all():
        raise ValueError('Finite probabilities between zero and one required')
    expected = frame.fraud_probability.ge(result['parameters']['threshold']).astype(int)
    if not expected.equals(frame.prediction):
        raise ValueError('Predictions do not use the recorded training threshold')
    metrics = metrics_for(frame.is_fraud, frame.prediction)
    if len(frame) != result['selection_rows'] or metrics != result['metrics']:
        raise ValueError('Saved predictions do not reproduce recorded selection metrics')
    slices = []
    for country, group in frame.groupby('country_code', sort=True):
        slices.append({'country_code': country, 'rows': len(group),
                       'fraud_rows': int(group.is_fraud.sum()),
                       **metrics_for(group.is_fraud, group.prediction)})
    # Examples contain identifiers, so output belongs under ignored artifacts/, never docs/.
    root = Path('artifacts').resolve()
    target = output_dir.resolve()
    if target == root or root not in target.parents:
        raise ValueError('Diagnostic output must be a new private directory beneath artifacts/')
    target.mkdir(parents=True, exist_ok=False)
    examples = []
    for name, truth, prediction, ascending in [('false_positive', 0, 1, False),
                                                ('false_negative', 1, 0, True)]:
        group = frame.loc[frame.is_fraud.eq(truth) & frame.prediction.eq(prediction)]
        sample = group.sort_values(['fraud_probability', 'country_code', 'order_id'],
                                   ascending=[ascending, True, True]).head(5).copy()
        sample.insert(0, 'error_type', name)
        examples.append(sample)
    pd.concat(examples).to_csv(target / 'private_error_examples.csv', index=False)
    report = {'scope': 'base_selection_val_v1 only; fixed V1 threshold; no final-test input',
              'dataset_version': result['dataset_version'], 'model_version': result['model_version'],
              'artifact_sha256': result['artifact']['sha256'],
              'prediction_sha256': hashlib.sha256(predictions_path.read_bytes()).hexdigest(),
              'rows': len(frame), 'threshold': result['parameters']['threshold'],
              'metrics': metrics, 'country_slices': slices,
              'flagged_rows': int(frame.prediction.sum()),
              'within_0_01_of_threshold': int((frame.fraud_probability - result['parameters']['threshold']).abs().le(.01).sum()),
              'private_example_rows': sum(len(sample) for sample in examples),
              'final_test_opened': False}
    (target / 'aggregate.json').write_text(json.dumps(report, indent=2, allow_nan=False), encoding='utf-8')
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--result', type=Path, required=True)
    parser.add_argument('--output-dir', type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(diagnose(args.result, args.output_dir), indent=2, allow_nan=False))


if __name__ == '__main__':
    main()

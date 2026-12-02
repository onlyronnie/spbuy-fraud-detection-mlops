import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import pandas as pd

from scripts.diagnose_shajesh_v1 import diagnose
from src.ml.models.shajesh_v1 import metrics_for


class DiagnosticTests(unittest.TestCase):
    def test_selection_examples_are_private_and_metrics_drift_is_rejected(self):
        Path('artifacts').mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir='artifacts') as folder:
            folder = Path(folder)
            rows = pd.DataFrame({'country_code': ['MY'] * 4,
                                 'order_id': ['a', 'b', 'c', 'd'],
                                 'is_fraud': [0, 1, 0, 1], 'prediction': [1, 0, 0, 1],
                                 'fraud_probability': [.8, .2, .1, .9]})
            rows.to_csv(folder / 'selection_predictions.csv', index=False)
            result = {'selection_rows': 4, 'parameters': {'threshold': .5},
                      'metrics': metrics_for(rows.is_fraud, rows.prediction),
                      'dataset_version': 'synthetic', 'model_version': 'synthetic',
                      'artifact': {'sha256': 'a' * 64}}
            with patch('scripts.diagnose_shajesh_v1.validated_result', return_value=(result, None)):
                report = diagnose(folder / 'result.json', folder / 'diagnosis')
                self.assertEqual(report['private_example_rows'], 2)
                self.assertEqual(report['flagged_rows'], 2)
                self.assertFalse(report['final_test_opened'])
                self.assertNotIn('order_id', json.dumps(report))
                private = pd.read_csv(folder / 'diagnosis/private_error_examples.csv')
                self.assertEqual(set(private.order_id), {'a', 'b'})
                with self.assertRaises(FileExistsError):
                    diagnose(folder / 'result.json', folder / 'diagnosis')
                with self.assertRaisesRegex(ValueError, 'private directory'):
                    diagnose(folder / 'result.json', Path('docs/unsafe'))
                rows.loc[0, 'is_fraud'] = 1
                rows.to_csv(folder / 'selection_predictions.csv', index=False)
                with self.assertRaisesRegex(ValueError, 'recorded selection metrics'):
                    diagnose(folder / 'result.json', folder / 'drifted')

    def test_changed_threshold_predictions_are_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            rows = pd.DataFrame({'country_code': ['MY'], 'order_id': ['a'],
                                 'is_fraud': [1], 'prediction': [0], 'fraud_probability': [.9]})
            rows.to_csv(folder / 'selection_predictions.csv', index=False)
            result = {'parameters': {'threshold': .5}}
            with patch('scripts.diagnose_shajesh_v1.validated_result', return_value=(result, None)):
                with self.assertRaisesRegex(ValueError, 'recorded training threshold'):
                    diagnose(folder / 'result.json', folder / 'out')

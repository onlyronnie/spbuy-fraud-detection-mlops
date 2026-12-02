import hashlib
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

import numpy as np

from scripts.retrieve_shajesh_v1 import retrieve


class RetrievalTests(unittest.TestCase):
    def test_wrong_run_metrics_stop_before_artifact_loading(self):
        with tempfile.TemporaryDirectory() as folder:
            evidence = Path(folder) / 'evidence.json'
            evidence.write_text(json.dumps({'mlflow': {'run_id': 'original'},
                                             'metrics': {'recall': .6}}))
            client = MagicMock()
            client.get_run.return_value = SimpleNamespace(
                info=SimpleNamespace(run_id='original', status='FINISHED'),
                data=SimpleNamespace(metrics={'recall': .59}))
            fake_mlflow = MagicMock(__version__='3.18.0')
            fake_mlflow.tracking.MlflowClient.return_value = client
            load = fake_mlflow.sklearn.load_model
            with patch.dict('sys.modules', {'mlflow': fake_mlflow}):
                with self.assertRaisesRegex(ValueError, 'metric mismatch'):
                    retrieve(evidence, 'https://example.test')
                client.download_artifacts.assert_not_called()
                load.assert_not_called()

    def test_original_hash_and_source_run_are_required(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            original = folder / 'pipeline.joblib'
            original.write_bytes(b'fixture only; never unpickled')
            digest = hashlib.sha256(original.read_bytes()).hexdigest()
            record = {'mlflow': {'run_id': 'original', 'model_uri': 'models:/m-fixture',
                                'source_commit': 'a' * 40, 'reload_predictions': [0, 0, 0]},
                      'metrics': {'recall': .6}, 'dataset_version': 'fixture',
                      'artifact_sha256': digest, 'model_version':'shajesh-tree-v1'}
            evidence = folder / 'evidence.json'
            evidence.write_text(json.dumps(record))
            client = MagicMock()
            client.get_run.return_value = SimpleNamespace(
                info=SimpleNamespace(run_id='original', status='FINISHED'),
                data=SimpleNamespace(metrics={'recall': .6}, tags={
                    'student_id': 'shajesh', 'model_version': 'shajesh-tree-v1',
                    'dataset_version': 'fixture', 'source_commit': 'a' * 40,
                    'fitted_artifact_sha256': digest}))
            client.download_artifacts.return_value = str(original)
            client.get_logged_model.return_value = SimpleNamespace(source_run_id='other')
            fake_mlflow = MagicMock(__version__='3.18.0')
            fake_mlflow.tracking.MlflowClient.return_value = client
            load = fake_mlflow.sklearn.load_model
            with patch.dict('sys.modules', {'mlflow': fake_mlflow}):
                with self.assertRaisesRegex(ValueError, 'original run'):
                    retrieve(evidence, 'https://example.test')
                load.assert_not_called()
                client.get_logged_model.return_value.source_run_id = 'original'
                load.return_value.predict.return_value = np.array([0, 0, 0])
                self.assertTrue(retrieve(evidence, 'https://example.test')['metrics_match'])
                original.write_bytes(b'tampered')
                with self.assertRaisesRegex(ValueError, 'hash mismatch'):
                    retrieve(evidence, 'https://example.test')

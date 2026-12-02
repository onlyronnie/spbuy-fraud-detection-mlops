import hashlib
import json
from contextlib import redirect_stderr
from dataclasses import replace
from io import StringIO
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import joblib
import numpy as np
from pandas.testing import assert_frame_equal
from sklearn.ensemble import RandomForestClassifier

from scripts.train_shajesh_v2 import main, synthetic_training
from src.ml.features import build_features
from src.ml.models import shajesh_v2
from src.ml.runner import _validate_success
from src.ml.training_contract import TrainingRequest, validate_result


def request_for(tmp):
    def frame(seed, rows, prefix):
        result = synthetic_training(seed, rows)
        result['order_id'] = [f'{prefix}-order-{index}' for index in result.index]
        result['customer_id'] = prefix + '-' + result.customer_id.astype(str)
        return result

    training = frame(42, 1200, 'train')
    selection = frame(43, 120, 'selection')
    selection['payment_method'] = 'selection-only-payment'
    selection['order_value'] = 1000000.
    config = {'status': 'approved', 'selection_reference': 'base_selection_val_v1',
              'minimum_recall': .60, 'group_by_customer': True, 'cv_folds': 3, 'seed': 42,
              'approval_links': {name: f'https://github.com/example/test/issues/1#{name}'
                                 for name in ('shajesh', 'elan', 'titus', 'veron')}}
    return TrainingRequest('shajesh', shajesh_v2.MODEL_VERSION, training, selection,
                           config, 42, 'synthetic-test-only', Path(tmp) / 'output')


class ForestTests(unittest.TestCase):
    def test_missing_baseline_blocks_entrypoint_and_cli_before_reading_selection(self):
        with tempfile.TemporaryDirectory() as folder:
            request = request_for(folder)
            with patch.object(shajesh_v2, 'validate_request') as validate:
                result = shajesh_v2.train(request)
            validate.assert_not_called()
            validate_result(result)
            self.assertEqual(result['error']['code'], 'BASELINE_DECISION_PENDING')
            self.assertFalse(request.artifact_dir.exists())
            config = Path(folder) / 'no-decision.json'
            config.write_text(json.dumps(request.evaluation_config), encoding='utf-8')
            with (patch('scripts.train_shajesh_v2.build_request') as loader,
                  redirect_stderr(StringIO()) as stderr, self.assertRaises(SystemExit) as raised):
                main(['--artifact-dir', str(request.artifact_dir), '--evaluation-config', str(config)])
            self.assertEqual(raised.exception.code, 2)
            self.assertIn('Official evaluation requires a recorded #171 decision', stderr.getvalue())
            loader.assert_not_called()

    def test_contract_runner_reload_and_fold_local_preprocessing(self):
        with tempfile.TemporaryDirectory() as folder:
            request = request_for(folder)
            # Authorisation boundary is mocked for synthetic-only contract coverage.
            decision = {'model_version': shajesh_v2.BASELINE, 'evidence_url': 'synthetic-test'}
            before_train = request.train.copy(deep=True)
            before_selection = request.selection.copy(deep=True)
            observed = []
            factory = shajesh_v2.forest_pipeline

            def capture(seed, size):
                pipeline = factory(seed, size)
                original_fit = pipeline.fit

                def fit(features, labels):
                    result = original_fit(features, labels)
                    observed.append((features.index.copy(), pipeline))
                    return result

                pipeline.fit = fit
                return pipeline

            # Keep the capture wrapper out of the persisted pipeline.
            def save(model, artifact):
                del model.pipeline.fit
                return joblib.dump(model, artifact)

            with (patch.object(shajesh_v2, 'baseline_decision', return_value=decision),
                  patch.object(shajesh_v2, 'forest_pipeline', side_effect=capture),
                  patch.object(shajesh_v2, 'joblib', wraps=joblib) as serialization):
                serialization.dump.side_effect = save
                result = shajesh_v2.train(request)
            self.assertEqual(result['status'], 'success', result)
            validate_result(result)
            _validate_success(result, request)
            self.assertEqual(result['artifact']['sha256'],
                             hashlib.sha256(Path(result['artifact']['path']).read_bytes()).hexdigest())
            self.assertEqual(len(observed), 7)
            for indexes, pipeline in observed:
                fit_features = build_features(request.train.loc[indexes])
                prep = pipeline['preprocess'].named_transformers_
                self.assertAlmostEqual(prep['numeric']['impute'].statistics_[0],
                                       fit_features.log_order_value.median())
                self.assertNotIn('selection-only-payment', prep['category']['encode'].categories_[0])
            artifact = joblib.load(result['artifact']['path'])
            self.assertIsInstance(artifact.pipeline['model'], RandomForestClassifier)
            self.assertIn(artifact.pipeline['model'].n_estimators, (8, 16))
            features = build_features(request.selection)
            scores = artifact.predict_proba(features)[:, list(artifact.classes_).index(1)]
            np.testing.assert_array_equal(artifact.predict(features), scores >= artifact.threshold)
            self.assertEqual(shajesh_v2.metrics_for(request.selection.is_fraud, artifact.predict(features)),
                             result['metrics'])
            assert_frame_equal(request.train, before_train)
            assert_frame_equal(request.selection, before_selection)

    def test_rejects_leaked_customer_groups_and_wrong_model_identity(self):
        with tempfile.TemporaryDirectory() as folder:
            request = request_for(folder)
            invalid = replace(request, model_version='other-model')
            self.assertEqual(shajesh_v2.train(invalid)['error']['code'], 'INVALID_REQUEST')
            request.selection.loc[0, ['country_code', 'customer_id']] = request.train.loc[
                0, ['country_code', 'customer_id']]
            with patch.object(shajesh_v2, 'baseline_decision', return_value={'synthetic': True}):
                self.assertEqual(shajesh_v2.train(request)['error']['code'], 'INVALID_REQUEST')

    def test_training_only_is_deterministic_and_chooses_by_oof_precision(self):
        frame = synthetic_training(42, 1200)
        a, first = shajesh_v2.fit_training(frame, 42, 3, .6)
        b, second = shajesh_v2.fit_training(frame, 42, 3, .6)
        self.assertEqual(first['parameters'], second['parameters'])
        self.assertEqual({c['n_estimators'] for c in first['candidates']}, {8, 16})
        self.assertTrue(all(c['metrics']['recall'] >= .60 for c in first['candidates']))
        expected = max(first['candidates'], key=lambda c: (c['metrics']['precision'], -c['n_estimators']))
        self.assertEqual(a.threshold, expected['threshold'])
        self.assertEqual(a.pipeline['model'].n_estimators, expected['n_estimators'])
        np.testing.assert_array_equal(a.predict_proba(build_features(frame)), b.predict_proba(build_features(frame)))


if __name__ == '__main__':
    unittest.main()

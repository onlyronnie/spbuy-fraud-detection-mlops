from copy import deepcopy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import joblib
import numpy as np
from pandas.testing import assert_frame_equal

from scripts.demo_training_contract import example_request, run_demo
from src.ml.features import build_features
from src.ml.training_contract import validate_request, validate_result, ContractError


class ContractTests(unittest.TestCase):
    def test_success_reload_and_training_only_statistics(self):
        with tempfile.TemporaryDirectory() as folder:
            request = example_request(folder)
            request.selection.loc[:, 'order_value'] = 1000000
            request.selection.loc[:, 'payment_method'] = 'heldout-only'
            before = request.train.copy(deep=True)
            result = run_demo(request)
            validate_result(result)
            self.assertEqual(result['status'], 'success')
            self.assertTrue(result['demonstration'])
            pipeline = joblib.load(result['artifact']['path'])
            numeric = pipeline['preprocess'].named_transformers_['numeric']
            expected = build_features(request.train).log_order_value.median()
            self.assertAlmostEqual(numeric['impute'].statistics_[0], expected)
            cats = pipeline['preprocess'].named_transformers_['category']['encode'].categories_
            self.assertNotIn('heldout-only', cats[0])
            predictions = pipeline.predict(build_features(request.selection))
            self.assertEqual(len(predictions), len(request.selection))
            assert_frame_equal(request.train, before)

    def test_failure_is_structured_and_does_not_write_artifact(self):
        with tempfile.TemporaryDirectory() as folder:
            result = run_demo(example_request(folder), force_failure=True)
            validate_result(result)
            self.assertEqual(result['error']['code'], 'DEMONSTRATION_FAILURE')
            self.assertEqual(list(Path(folder).iterdir()), [])

    def test_order_overlap_rejected(self):
        request = example_request('.')
        request.selection.loc[0, 'order_id'] = request.train.loc[0, 'order_id']
        with self.assertRaisesRegex(ContractError, 'order IDs overlap'): validate_request(request)

    def test_customer_overlap_rejected(self):
        request = example_request('.')
        request.selection.loc[0, 'customer_id'] = request.train.loc[0, 'customer_id']
        with self.assertRaisesRegex(ContractError, 'customer groups overlap'): validate_request(request)

    def test_production_rejects_unapproved_protocol(self):
        request = example_request('.'); request.demonstration = False
        with self.assertRaises(ContractError): validate_request(request)

    def test_canonical_selection_reference_is_accepted_only_with_required_metadata(self):
        request = example_request('.')
        request.demonstration = False
        # Synthetic pointers test validation shape only, not actual human approvals.
        request.evaluation_config.update(status='approved',
            selection_reference='base_selection_val_v1',
            approval_links={name: f'https://github.com/example/test/issues/1#{name}'
                            for name in ('shajesh', 'veron', 'elan', 'titus')})
        validate_request(request)
        request.evaluation_config['selection_reference'] = 'candidate_base_selection_validation_v1.csv'
        with self.assertRaisesRegex(ContractError, 'Approved selection reference'):
            validate_request(request)

    def test_malformed_configuration_and_artifact_digest_rejected(self):
        request = example_request('.')
        request.evaluation_config = None
        with self.assertRaises(ContractError): validate_request(request)
        with tempfile.TemporaryDirectory() as folder:
            result = run_demo(example_request(folder))
            result['artifact']['sha256'] = 'x' * 64
            with self.assertRaises(ContractError): validate_result(result)

    def test_invalid_labels_missing_columns_and_seed_rejected(self):
        for change in ('labels', 'columns', 'seed', 'floor'):
            request = example_request('.')
            if change == 'labels': request.train.loc[0, 'is_fraud'] = 2
            if change == 'columns': request.train = request.train.drop(columns='payment_method')
            if change == 'seed': request.seed = True
            if change == 'floor': request.evaluation_config['minimum_recall'] = float('nan')
            with self.subTest(change=change), self.assertRaises(ContractError): validate_request(request)

    def test_artifact_is_not_silently_overwritten(self):
        with tempfile.TemporaryDirectory() as folder:
            request = example_request(folder)
            self.assertEqual(run_demo(request)['status'], 'success')
            self.assertEqual(run_demo(request)['error']['code'], 'ARTIFACT_EXISTS')

    def test_nonfinite_metrics_and_ambiguous_failure_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            success = run_demo(example_request(folder))
            invalid = deepcopy(success); invalid['metrics']['recall'] = float('nan')
            with self.assertRaises(ContractError): validate_result(invalid)
            invalid = deepcopy(success); invalid['status'] = 'failure'
            with self.assertRaises(ContractError): validate_result(invalid)

    def test_cli_exit_codes_and_json(self):
        with tempfile.TemporaryDirectory() as folder:
            command = [sys.executable, '-m', 'scripts.demo_training_contract', '--artifact-dir', folder]
            cwd = Path(__file__).resolve().parents[1]
            success = subprocess.run(command, cwd=cwd, capture_output=True, text=True, timeout=30)
            failure = subprocess.run(command + ['--fail'], cwd=cwd, capture_output=True, text=True, timeout=30)
            self.assertEqual(success.returncode, 0, success.stderr)
            self.assertEqual(failure.returncode, 1, failure.stderr)
            self.assertEqual(json.loads(success.stdout)['status'], 'success')
            self.assertEqual(json.loads(failure.stdout)['status'], 'failure')

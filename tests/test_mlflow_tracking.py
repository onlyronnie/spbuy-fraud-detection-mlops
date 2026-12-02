from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, Mock, patch

import joblib
from sklearn.dummy import DummyClassifier

try:
    from src.ml.tracking import TrackingError, _inputs, _verify, log_model
except ImportError:
    TrackingError = None


@unittest.skipIf(TrackingError is None, 'Reviewed shared training-contract dependency required')
class TrackingTests(unittest.TestCase):
    def test_etl_model_source_bundle_preserves_dependencies_and_fallback(self):
        from src.ml.models.veron_v1 import ThresholdedModel
        from src.ml.tracking import _model_source_paths, _source_digest, _source_files, _stage_sources

        model = ThresholdedModel(None, .6)
        result = {'model_version': 'veron-v2-logreg-crosses'}
        selected = _model_source_paths(result, {}, model)
        self.assertIn('ml/models/veron_v2.py', selected)
        self.assertIn('data/quality.py', selected)
        self.assertIsNone(_model_source_paths(result, {'purpose': 'graded-v2'}, model))
        self.assertIsNone(_model_source_paths({'model_version': 'future-model'}, {}, model))
        digest = _source_digest(_source_files(selected))
        with tempfile.TemporaryDirectory() as folder:
            source = Path(_stage_sources(Path(folder), digest, selected))
            self.assertEqual({p.relative_to(source).as_posix() for p in source.rglob('*.py')},
                             set(selected))
            with self.assertRaisesRegex(TrackingError, 'SOURCE_CHANGED_DURING_LOGGING'):
                _stage_sources(Path(folder), '0' * 64, selected)

    def test_titus_settings_sidecar_is_bound_to_the_fitted_receipt(self):
        with tempfile.TemporaryDirectory() as folder:
            result, context = self.fixture(Path(folder))
            result.pop('parameters')
            result.update(student_id='titus', model_version='titus-mlp-v1', threshold=.6)
            model = SimpleNamespace(predict=lambda x: x, threshold=.6)
            metadata = {key: result[key] for key in ('student_id', 'model_version', 'dataset_version',
                                                     'contract_version', 'threshold')}
            metadata.update(selection_metrics=result['metrics'], reference_sha256=context['reference_sha256'],
                            selection_reference=context['selection_reference'], algorithm='fixture',
                            settings={'seed': 42}, features=[], threshold_rule='fixture', seed=42,
                            cv_folds=5, minimum_recall=.6)
            sidecar = Path(folder)/'model_metadata.json'
            with patch('src.ml.tracking.joblib.load', return_value=model):
                sidecar.write_text(json.dumps(metadata), encoding='utf-8')
                self.assertEqual(_inputs(result, context)[2]['settings'], {'seed': 42})
                metadata['threshold'] = .61
                sidecar.write_text(json.dumps(metadata), encoding='utf-8')
                with self.assertRaisesRegex(TrackingError, 'MODEL_SETTINGS_RECEIPT_MISMATCH'):
                    _inputs(result, context)

    def test_graded_v2_purpose_requires_non_demo_result_and_source_revision(self):
        with tempfile.TemporaryDirectory() as folder:
            result, context = self.fixture(Path(folder))
            context.update(purpose='graded-v2', source_commit='c' * 40)
            with self.assertRaisesRegex(TrackingError, 'INVALID_TRACKING_PURPOSE'):
                _inputs(result, context)
            result['demonstration'] = False
            context.update(selection_reference='base_selection_val_v1', reference_dataset_version='b' * 64)
            _, _, _, identity, key = _inputs(result, context)
            self.assertEqual(identity['purpose'], 'graded-v2')
            self.assertEqual(identity['source_commit'], 'c' * 40)
            self.assertNotEqual(key, _inputs(result, {**context, 'source_commit': 'd' * 40})[-1])

    def fixture(self, folder):
        from src.ml.training_contract import CONTRACT_VERSION
        model = DummyClassifier(strategy='most_frequent').fit([[0], [1]], [0, 1])
        path = folder / 'model.joblib'; joblib.dump(model, path)
        result = {'contract_version': CONTRACT_VERSION, 'student_id': 'shared-demo',
            'model_version': 'dummy-v1', 'dataset_version': 'synthetic-only', 'status': 'success',
            'demonstration': True, 'error': None,
            'metrics': {'precision':0.,'recall':0.,'f1':0.,'true_negatives':1,
                        'false_positives':0,'false_negatives':1,'true_positives':0},
            'artifact':{'path':str(path),'sha256':hashlib.sha256(path.read_bytes()).hexdigest()},
            'parameters':{'algorithm':'DummyClassifier','strategy':'most_frequent','seed':42}}
        context = {'batch_id':'synthetic-batch','execution_id':'synthetic-execution','task_id':'demo',
                   'seconds':.1,'protocol_version':'synthetic','reference_sha256':'a'*64,
                   'selection_reference':'synthetic-selection'}
        return result, context

    def test_inputs_hash_settings_context_and_failure_are_checked_before_network(self):
        with tempfile.TemporaryDirectory() as folder:
            result, context = self.fixture(Path(folder))
            path, model, settings, identity, key = _inputs(result, context)
            self.assertEqual(len(key),64)
            self.assertEqual(settings['seed'],42)
            self.assertEqual(len(identity['bundled_source_sha256']),64)
            for name in ['seconds','protocol_version','selection_reference']:
                bad = deepcopy(context);bad.pop(name)
                with self.subTest(missing=name), self.assertRaises(TrackingError):
                    _inputs(result,bad)
            path.write_bytes(b'tampered')
            with self.assertRaisesRegex(TrackingError,'HASH_MISMATCH'):
                _inputs(result,context)

    def test_missing_model_settings_cannot_be_silently_omitted(self):
        with tempfile.TemporaryDirectory() as folder:
            result, context = self.fixture(Path(folder));result.pop('parameters')
            with self.assertRaisesRegex(TrackingError,'MODEL_SETTINGS_REQUIRED'):
                _inputs(result,context)

    def test_reference_and_training_versions_are_distinct_and_promotion_gate_is_retained(self):
        with tempfile.TemporaryDirectory() as folder:
            result, context = self.fixture(Path(folder))
            result['demonstration']=False
            result['dataset_version']='rds-cumulative-version'
            context['selection_reference']='base_selection_val_v1'
            with self.assertRaisesRegex(TrackingError,'REFERENCE_DATASET_VERSION_REQUIRED'):
                _inputs(result,context)
            context['reference_dataset_version']='b'*64
            context['promotion_gate']={'promotion_allowed':False,'triggers':['SELECTION_HISTORY_UNVERIFIED']}
            _,_,_,identity,_=_inputs(result,context)
            self.assertEqual(identity['dataset_version'],'rds-cumulative-version')
            self.assertEqual(identity['reference_dataset_version'],'b'*64)
            self.assertFalse(identity['promotion_allowed'])
            self.assertIn('SELECTION_HISTORY_UNVERIFIED',identity['promotion_gate_json'])

    def test_veron_contract_details_supply_settings_without_changing_owner_result(self):
        with tempfile.TemporaryDirectory() as folder:
            result,context=self.fixture(Path(folder));result.pop('parameters')
            result['details']={'model':'LogisticRegression','settings':{'C':1.},'threshold':.59}
            before=deepcopy(result)
            _,_,settings,_,_=_inputs(result,context)
            self.assertEqual(settings['settings'],{'C':1.})
            self.assertEqual(settings['threshold'],.59)
            self.assertEqual(result,before)

    def test_verified_retry_returns_same_finished_run_without_creating_another(self):
        with tempfile.TemporaryDirectory() as folder:
            result, context = self.fixture(Path(folder))
            fake = MagicMock(__version__='3.18.0')
            client = fake.tracking.MlflowClient.return_value
            fake.set_experiment.return_value.experiment_id = '99'
            client.search_runs.return_value = [SimpleNamespace(info=SimpleNamespace(status='FINISHED',run_id='original'))]
            with patch.dict('sys.modules',{'mlflow':fake}), \
                 patch.dict('os.environ',{'MLFLOW_TRACKING_URI':'http://example.test'}), \
                 patch('src.ml.tracking._verify',return_value={'status':'success','run_id':'original','phase_seconds':{}}):
                receipt = log_model(result,context)
            self.assertTrue(receipt['reused_existing_run'])
            self.assertGreaterEqual(receipt['phase_seconds']['tracking_setup_and_retry_lookup'], 0)
            fake.start_run.assert_not_called()

    def test_running_or_duplicate_finished_identity_cannot_create_new_run(self):
        with tempfile.TemporaryDirectory() as folder:
            result, context = self.fixture(Path(folder))
            for statuses in [['RUNNING'],['FINISHED','FINISHED']]:
                fake = MagicMock(__version__='3.18.0')
                fake.tracking.MlflowClient.return_value.search_runs.return_value = [
                    SimpleNamespace(info=SimpleNamespace(status=status,run_id=str(i)))
                    for i,status in enumerate(statuses)]
                with patch.dict('sys.modules',{'mlflow':fake}), \
                     patch.dict('os.environ',{'MLFLOW_TRACKING_URI':'http://example.test'}), \
                     self.assertRaises(TrackingError):
                    log_model(result,context)
                fake.start_run.assert_not_called()

    def test_transport_outage_requires_a_second_transport_failure(self):
        import requests
        from src.ml.tracking import _confirmed_lookup_outage

        endpoint = 'http://127.0.0.1:1'
        outer = RuntimeError('wrapper')
        outer.__cause__ = requests.ConnectionError('private endpoint')
        with patch('requests.get', side_effect=requests.Timeout) as probe:
            self.assertTrue(_confirmed_lookup_outage(outer, endpoint))
            probe.assert_called_once_with(endpoint + '/health', timeout=3, allow_redirects=False)
        with patch('requests.get') as probe:
            self.assertFalse(_confirmed_lookup_outage(outer, endpoint))
            self.assertFalse(_confirmed_lookup_outage(ValueError('bad model'), endpoint))
            probe.assert_called_once()
        with patch('requests.get', side_effect=requests.exceptions.InvalidURL):
            self.assertFalse(_confirmed_lookup_outage(outer, endpoint))

    def test_gateway_status_must_be_confirmed_by_live_bounded_health_probe(self):
        from http.server import BaseHTTPRequestHandler, HTTPServer
        from threading import Thread
        from mlflow.exceptions import MlflowException
        from mlflow.tracking import MlflowClient
        from src.ml.tracking import _confirmed_lookup_outage

        class Gateway(BaseHTTPRequestHandler):
            def do_GET(self):
                code = self.server.health if self.path == '/health' else self.server.lookup
                self.send_response(code)
                self.end_headers()

            def log_message(self, *_):
                pass

        with HTTPServer(('127.0.0.1', 0), Gateway) as server, patch.dict(
                'os.environ', {'MLFLOW_HTTP_REQUEST_MAX_RETRIES': '0',
                               'MLFLOW_HTTP_REQUEST_TIMEOUT': '2'}):
            worker = Thread(target=server.serve_forever, daemon=True)
            worker.start()
            endpoint = f'http://127.0.0.1:{server.server_port}'
            client = MlflowClient(tracking_uri=endpoint)

            def failed_lookup():
                with self.assertRaises(MlflowException) as raised:
                    client.get_experiment_by_name('fixture')
                return raised.exception

            try:
                for gateway in (502, 503, 504):
                    server.lookup = server.health = gateway
                    original = failed_lookup()
                    self.assertIsNone(original.__cause__)
                    self.assertIsNone(original.__context__)
                    self.assertTrue(_confirmed_lookup_outage(original, endpoint))
                for lookup, health in ((400, 200), (500, 500), (401, 503), (403, 503), (404, 503)):
                    server.lookup, server.health = lookup, health
                    self.assertFalse(_confirmed_lookup_outage(failed_lookup(), endpoint))
            finally:
                server.shutdown()
                worker.join()
        with patch.dict('os.environ', {'MLFLOW_HTTP_REQUEST_MAX_RETRIES': '0',
                                       'MLFLOW_HTTP_REQUEST_TIMEOUT': '2'}):
            self.assertTrue(_confirmed_lookup_outage(failed_lookup(), endpoint))

    def test_failed_or_deleted_remote_run_requires_reconciliation(self):
        with tempfile.TemporaryDirectory() as folder:
            result, context = self.fixture(Path(folder))
            for status, lifecycle in [('FAILED', 'active'), ('FINISHED', 'deleted')]:
                fake = MagicMock(__version__='3.18.0')
                client = fake.tracking.MlflowClient.return_value
                client.search_runs.return_value = [
                    SimpleNamespace(info=SimpleNamespace(status=status, lifecycle_stage=lifecycle))]
                with patch.dict('sys.modules', {'mlflow': fake}), \
                     patch.dict('os.environ', {'MLFLOW_TRACKING_URI': 'http://example.test'}), \
                     self.assertRaisesRegex(TrackingError, 'LOGGING_HISTORY_REQUIRES_RECONCILIATION'):
                    log_model(result, context)
                self.assertEqual(client.search_runs.call_args.kwargs['run_view_type'], 3)
                fake.start_run.assert_not_called()

    def test_readback_metrics_original_hash_model_link_and_load_are_required(self):
        with tempfile.TemporaryDirectory() as folder:
            result, context = self.fixture(Path(folder))
            path, _, _, identity, key = _inputs(result, context)
            tags={k:str(v).lower() if isinstance(v,bool) else str(v) for k,v in identity.items()}
            tags['etl_log_key']=key
            metrics={f'selection_{k}':v for k,v in result['metrics'].items()}
            metrics['training_seconds']=context['seconds']
            run=SimpleNamespace(info=SimpleNamespace(status='FINISHED',experiment_id='99'),
                                data=SimpleNamespace(tags=tags,metrics=metrics))
            client=MagicMock();client.get_run.return_value=run
            client.download_artifacts.return_value=str(path)
            client.search_logged_models.return_value=[SimpleNamespace(source_run_id='original',model_id='m-fixture')]
            fake=MagicMock()
            self.assertTrue(_verify(client,fake,'original',result,context,identity,key)['logged_model_load_verified'])
            phases = _verify(client, fake, 'original', result, context, identity, key)['phase_seconds']
            self.assertEqual(set(phases), {'run_readback', 'original_download', 'original_hash',
                                           'linked_model_lookup', 'linked_model_download_and_load'})
            self.assertTrue(all(seconds >= 0 for seconds in phases.values()))
            client.download_artifacts.reset_mock()
            verified_original = Mock()
            receipt = _verify(client, fake, 'original', result, context, identity, key,
                              verify_original=verified_original)
            client.download_artifacts.assert_called_once()
            verified_original.assert_called_once_with(Path(path))
            self.assertGreaterEqual(receipt['phase_seconds']['original_fresh_process_reload'], 0)
            with self.assertRaisesRegex(RuntimeError, 'reload failed'):
                _verify(client, fake, 'original', result, context, identity, key,
                        verify_original=Mock(side_effect=RuntimeError('reload failed')))

            run.data.metrics['selection_recall']=.9
            with self.assertRaisesRegex(TrackingError,'METRIC_MISMATCH'):
                _verify(client,fake,'original',result,context,identity,key)
            run.data.metrics['selection_recall']=0.
            path.write_bytes(b'not-the-original')
            with self.assertRaisesRegex(TrackingError,'ARTIFACT_HASH_MISMATCH'):
                _verify(client,fake,'original',result,context,identity,key)

    def test_server_errors_are_reported_without_raw_secret_text(self):
        with tempfile.TemporaryDirectory() as folder:
            result, context = self.fixture(Path(folder))
            fake=MagicMock(__version__='3.18.0')
            def fail_after_checking_output_mode(_):
                self.assertEqual(os.getenv('MLFLOW_SUPPRESS_PRINTING_URL_TO_STDOUT'),'true')
                raise RuntimeError('password=private-value')
            fake.set_experiment.side_effect=fail_after_checking_output_mode
            with patch.dict('sys.modules',{'mlflow':fake}), \
                 patch.dict('os.environ',{'MLFLOW_TRACKING_URI':'http://example.test',
                    'MLFLOW_SUPPRESS_PRINTING_URL_TO_STDOUT':'false'}):
                with self.assertRaises(TrackingError) as caught:
                    log_model(result,context)
                self.assertEqual(os.getenv('MLFLOW_SUPPRESS_PRINTING_URL_TO_STDOUT'),'false')
            self.assertNotIn('private-value',str(caught.exception))
            self.assertEqual(set(caught.exception.phase_seconds),
                             {'local_fitted_validation', 'unattributed_failure_seconds'})
            self.assertGreaterEqual(caught.exception.phase_seconds['unattributed_failure_seconds'], 0)


if __name__=='__main__':
    unittest.main()

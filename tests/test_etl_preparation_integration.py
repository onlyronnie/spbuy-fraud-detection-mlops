"""Run real PBI-27/28/29/30 functions against permitted localhost fixtures."""

from concurrent.futures.process import BrokenProcessPool
from contextlib import ExitStack, redirect_stdout
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from io import StringIO
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from threading import Thread
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

import yaml

from scripts.demo_training_contract import example_request
from src.ml.runner import load_manifest

from src.etl.main import build_services, main, run_pipeline


class QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, *_):
        pass


class PreparationIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fixture_dir = Path(__file__).resolve().parent / 'fixtures/batches'
        cls.server = ThreadingHTTPServer(('127.0.0.1', 0), partial(QuietHandler, directory=str(cls.fixture_dir)))
        cls.thread = Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown(); cls.server.server_close(); cls.thread.join(timeout=5)

    def run_batch(self, suffix):
        args = SimpleNamespace(prepare_only=True, timeout=10)
        services, manifest = build_services(args, 'integration')
        port = self.server.server_address[1]
        urls = {name: f'http://127.0.0.1:{port}/{name}_{suffix}.csv'
                for name in ('customers', 'orders', 'labels')}
        with tempfile.TemporaryDirectory() as folder:
            report = run_pipeline(urls, suffix, 'integration', folder, services, manifest, True)
            self.assertEqual(json.loads((Path(folder)/'integration/summary.json').read_text()), report)
            return report

    def test_valid_practice_batch_downloads_cleans_joins_without_rds(self):
        report = self.run_batch('practice_valid')
        self.assertEqual(report['status'], 'prepared')
        self.assertFalse(report['data_committed'])
        joined = next(s for s in report['stages'] if s['stage'] == 'join')
        self.assertEqual(joined['detail']['rows'], 200)
        self.assertTrue(all(s['status'] == 'skipped' for s in report['stages'][4:]))

    def test_missing_column_batch_is_rejected_before_clean_load_or_train(self):
        report = self.run_batch('practice_missing_column')
        self.assertEqual(report['status'], 'failure')
        self.assertFalse(report['data_committed'])
        validation = report['stages'][1]
        self.assertEqual(validation['status'], 'failure')
        self.assertEqual(validation['error']['code'], 'VALIDATE_FAILED')
        self.assertIn('payment_method', validation['error']['reason'])
        self.assertIn('is_fraud', validation['error']['reason'])
        self.assertTrue(all(s['status'] == 'skipped' for s in report['stages'][2:]))

    def test_one_command_cli_preparation_returns_prepared_without_database_writes(self):
        for suffix, exit_code, status in (
            ('practice_dirty', 0, 'prepared'),
            ('practice_missing_column', 1, 'failure'),
        ):
            with self.subTest(batch=suffix), tempfile.TemporaryDirectory() as folder:
                port = self.server.server_address[1]
                command = [sys.executable, '-m', 'src.etl.main', '--batch-id', suffix,
                           '--prepare-only', '--output-root', folder]
                for name in ('customers', 'orders', 'labels'):
                    command += [f'--{name}-url',
                                f'http://127.0.0.1:{port}/{name}_{suffix}.csv?token=private-test']
                env = {key: value for key, value in os.environ.items() if key.upper() != 'PYTHONPATH'}
                result = subprocess.run(command, capture_output=True, text=True, timeout=60, env=env,
                                        cwd=Path(__file__).resolve().parents[1])
                self.assertEqual(result.returncode, exit_code, result.stderr)
                report = json.loads(result.stdout)
                self.assertEqual(report['status'], status)
                self.assertFalse(report['data_committed'])
                run = Path(folder) / report['execution_id']
                log = (run / f'batch_{suffix}.log').read_text(encoding='utf8')
                self.assertNotIn('private-test', result.stdout + result.stderr + log)
                if exit_code == 0:
                    self.assertEqual(report['stages'][3]['detail']['rows'], 200)
                else:
                    stage = json.loads((run / 'validate.json').read_text(encoding='utf8'))
                    self.assertEqual(stage, report['stages'][1])
                    self.assertIn(stage['error']['reason'], log)
                    self.assertTrue(all(s['status'] == 'skipped' for s in report['stages'][2:]))

    def full_command(self, folder, manifest):
        config = folder / 'evaluation.json'
        config.write_text(json.dumps({'dataset_version': 'synthetic-reference'}), encoding='utf8')
        spec = folder / 'manifest.yaml'
        spec.write_text(yaml.safe_dump(manifest), encoding='utf8')
        args = ['--batch-id', 'practice_valid', '--output-root', str(folder / 'runs'),
                '--manifest', str(spec), '--evaluation-config', str(config),
                '--reference-dir', str(folder), '--practice-schema', 'spbuy_etl_rehearsal']
        port = self.server.server_address[1]
        for name in ('customers', 'orders', 'labels'):
            args += [f'--{name}-url', f'http://127.0.0.1:{port}/{name}_practice_valid.csv']
        return args

    def fake_adapters(self, stack):
        db = stack.enter_context(patch('src.db.connection.get_engine'))
        check = stack.enter_context(patch('src.etl.main._check_practice_target', return_value='a' * 64))
        load = stack.enter_context(patch('src.db.load.load_cleaned_batch'))
        stack.enter_context(patch('src.db.load.batch_state', return_value=('loaded', None)))
        stack.enter_context(patch('src.db.load.load_counts', side_effect=lambda value, _: value))
        record = stack.enter_context(patch('src.db.load.record_post_load'))
        cumulative = stack.enter_context(patch('src.db.training_data.load_training_data',
                                               return_value=(None, 'synthetic-cumulative', {'rows': 200})))
        prepare = stack.enter_context(patch('src.ml.cumulative_partitions.prepare_request',
                                            side_effect=lambda data, config, refs, out: example_request(out)))
        stack.enter_context(patch('src.ml.cumulative_partitions.validate_partition_context'))
        logger = stack.enter_context(patch('src.ml.tracking.log_model',
                                           side_effect=lambda result, context: {
                                               'status': 'success', 'run_id': context['task_id']}))
        return SimpleNamespace(db=db, check=check, load=load, record=record, cumulative=cumulative,
                               prepare=prepare, logger=logger)

    def invoke(self, arguments, workers, exit_code):
        output = StringIO()
        with patch.dict(os.environ, {'SPBUY_MODEL_WORKERS': workers}), redirect_stdout(output):
            self.assertEqual(main(arguments), exit_code)
        return json.loads(output.getvalue())

    def test_full_etl_spawns_workers_after_commit_and_logs_successes_in_parent(self):
        manifest = load_manifest(Path('config/model_tasks_demo.yaml'))
        with tempfile.TemporaryDirectory() as temp, ExitStack() as stack:
            folder = Path(temp)
            fake = self.fake_adapters(stack)
            fake.load.return_value = [{'inserted': 200}]
            timeline = MagicMock()
            for name in ('check', 'load', 'record', 'cumulative', 'prepare', 'logger'):
                timeline.attach_mock(getattr(fake, name), name)
            parent_pids = []

            def log(result, context):
                parent_pids.append(os.getpid())
                if context['task_id'] == 'first-success':
                    raise RuntimeError('synthetic logging outage')
                return {'status': 'success', 'run_id': 'local-verified-receipt'}

            fake.logger.side_effect = log
            report = self.invoke(self.full_command(folder, manifest), '2', 1)
            training = next(stage['detail'] for stage in report['stages'] if stage['stage'] == 'training')
            model_report = json.loads((folder / 'runs' / report['execution_id'] /
                                       'models/summary.json').read_text())
            self.assertEqual(training['execution']['workers'], 2)
            self.assertEqual(training['execution']['start_method'], 'spawn')
            self.assertTrue(all(task['worker']['pid'] != os.getpid() for task in model_report['tasks']))
            self.assertEqual([m['training_status'] for m in report['models']], ['success', 'failure', 'success'])
            self.assertEqual([m['logging_status'] for m in report['models']], ['failure', 'skipped', 'success'])
            self.assertEqual(parent_pids, [os.getpid(), os.getpid()])
            self.assertEqual([item[0] for item in timeline.mock_calls],
                             ['check', 'load', 'record', 'cumulative', 'prepare',
                              'logger', 'logger', 'record'])
            self.assertTrue(report['data_committed'])
            self.assertEqual(report['post_load_state'], 'failed')
            self.assertEqual([call.args[3] for call in fake.record.call_args_list], ['pending', 'failed'])
            fake.load.assert_called_once()
            fake.cumulative.assert_called_once()
            fake.prepare.assert_called_once()

    def test_worker_disruption_retains_commit_and_rerun_records_done(self):
        manifest = load_manifest(Path('config/model_tasks_demo.yaml'))
        manifest['tasks'][1]['entrypoint'] = 'scripts.demo_model_runner:success'
        with tempfile.TemporaryDirectory() as temp, ExitStack() as stack:
            fake = self.fake_adapters(stack)
            fake.load.side_effect = [[{'inserted': 200}], [{'inserted': 0}]]
            args = self.full_command(Path(temp), manifest)

            # Simulate a broken pool at dispatch. #381 also tests actual worker exit.
            future = MagicMock()
            future.result.side_effect = BrokenProcessPool()
            with (patch('src.ml.runner.ProcessPoolExecutor') as pool,
                  patch('src.ml.runner.wait', return_value=({future}, set()))):
                submit = pool.return_value.__enter__.return_value.submit
                submit.side_effect = [future, BrokenProcessPool()]
                failed = self.invoke(args, '2', 1)
            self.assertTrue(failed['data_committed'])
            self.assertEqual(failed['post_load_state'], 'failed')
            self.assertEqual([m['training_error_code'] for m in failed['models']],
                             ['WORKER_POOL_BROKEN', 'TASK_NOT_STARTED', 'TASK_NOT_STARTED'])
            fake.logger.assert_not_called()
            recovered = self.invoke(args, '2', 0)
            self.assertTrue(recovered['data_committed'])
            self.assertEqual(recovered['post_load_state'], 'done')
            self.assertEqual(recovered['stages'][4]['detail']['counts'], [{'inserted': 0}])
            self.assertNotEqual(failed['execution_id'], recovered['execution_id'])
            self.assertEqual([call.args[3] for call in fake.record.call_args_list],
                             ['pending', 'failed', 'pending', 'done'])
            self.assertEqual(fake.logger.call_count, 3)

    def test_invalid_workers_fail_before_download_or_database(self):
        manifest = load_manifest(Path('config/model_tasks_demo.yaml'))
        for workers, override in [('0', ''), ('1', '2')]:
            with self.subTest(workers=workers), tempfile.TemporaryDirectory() as temp, ExitStack() as stack:
                fake = self.fake_adapters(stack)
                stack.enter_context(patch.dict(os.environ, {'SPBUY_MODEL_NATIVE_THREADS': override}))
                download = stack.enter_context(patch('src.etl.cli.download_batch'))
                result = self.invoke(self.full_command(Path(temp), manifest), workers, 2)
                self.assertEqual(result['error'], {'code': 'ETL_SETUP_FAILED', 'type': 'ManifestError'})
                download.assert_not_called()
                fake.db.assert_not_called()
                fake.load.assert_not_called()

    def test_practice_target_failure_cannot_reach_the_loader(self):
        manifest = load_manifest(Path('config/model_tasks_demo.yaml'))
        with tempfile.TemporaryDirectory() as temp, ExitStack() as stack:
            fake = self.fake_adapters(stack)
            fake.check.side_effect = ValueError('Practice view failed verification')
            report = self.invoke(self.full_command(Path(temp), manifest), '2', 1)
        fake.load.assert_not_called()
        fake.cumulative.assert_not_called()
        fake.logger.assert_not_called()
        self.assertEqual(report['stages'][4]['status'], 'failure')

    def test_practice_target_requires_actual_database_and_local_labelled_view(self):
        from src.etl.main import _check_practice_target

        engine = MagicMock()
        connection = engine.connect.return_value.__enter__.return_value
        schema = 'spbuy_etl_rehearsal'
        for actual, dependencies in (
                ('spbuy', []), (schema, [('spbuy', 'orders')]),
                (schema, [(schema, name) for name in ('orders', 'labels', 'customer_snapshots')])):
            database = MagicMock()
            database.scalar_one.return_value = actual
            definition = MagicMock()
            definition.scalar_one_or_none.return_value = 'SELECT local practice rows'
            connection.execute.side_effect = [database, definition, dependencies]
            if actual != schema or len(dependencies) != 3:
                with self.assertRaises(ValueError):
                    _check_practice_target(engine, schema)
            else:
                self.assertRegex(_check_practice_target(engine, schema), r'^[a-f0-9]{64}$')


if __name__ == '__main__':
    unittest.main()

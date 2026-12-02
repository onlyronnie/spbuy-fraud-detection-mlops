"""Synthetic orchestration checks with RDS, model and logging test doubles."""

from contextlib import redirect_stdout
from copy import deepcopy
from io import StringIO
import json
import os
from pathlib import Path
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, call, patch

import pandas as pd

from scripts.demo_training_contract import example_request
from src.ml.runner import load_manifest, run_manifest

from src.etl.main import (Services, _outer_training_admission, _publisher_budget,
                          build_services, main, run_pipeline)
from src.etl.retrain import retrain_after_load

URLS = {name: f'https://example.test/{name}_practice.csv?token=private-test'
        for name in ('customers', 'orders', 'labels')}
MANIFEST = {'tasks': [{'id': 'one', 'mandatory': True}, {'id': 'two', 'mandatory': True}]}


def training_report():
    return {'status': 'success', 'dataset_version': 'synthetic',
            'selection_reference': 'synthetic-selection', 'protocol_version': 'synthetic',
            'reference_sha256': 'a' * 64,
            'tasks': [{'task_id': name, 'mandatory': True, 'seconds': .01,
                       'result': {'status': 'success', 'student_id': name}}
                      for name in ('one', 'two')]}


def synchronized_publisher(result, context):
    root = Path(result['fixture'])
    name = context['task_id']
    assert os.environ['OMP_NUM_THREADS'] == '1'
    (root / f'{name}.started').touch()
    deadline = time.monotonic() + 20
    while not (root / 'release').exists() and time.monotonic() < deadline:
        time.sleep(.02)
    assert (root / 'release').exists()
    assert (root / f'{name}.fit').read_text() == name
    if name == 'two':
        raise ValueError('injected failure')
    return {'status': 'success', 'run_id': f'run-{name}'}


def unavailable_publisher(result, context):
    from src.ml.tracking import TrackingError

    (Path(result['fixture']) / f"{context['task_id']}.started").touch()
    error = TrackingError('TRACKING_TRANSPORT_UNAVAILABLE')
    error.logging_identity = 'same-on-retry'
    raise error


class OrchestrationTests(unittest.TestCase):
    def test_three_worker_preflight_and_dispatch_use_the_same_policy(self):
        from src.ml.runner import ManifestError

        gib = 1024 ** 3
        args = SimpleNamespace(prepare_only=False, partition_entrypoint='test:prepare',
                               logging_entrypoint='test:log', publisher_workers=2,
                               evaluation_config=Path('config/model_evaluation.json'),
                               manifest=Path('config/model_tasks.yaml'))
        for initial, at_dispatch in ((5, 5), (6, 6), (6, 5)):
            with self.subTest(initial=initial, at_dispatch=at_dispatch), patch.dict(
                    os.environ, {'SPBUY_MODEL_WORKERS': '3'}), patch(
                    'src.ml.runner.available_cpus', return_value=12), patch(
                    'src.ml.runner.available_memory', return_value=initial*gib) as memory, patch(
                    'src.etl.main._resolve'), patch('src.ml.runner.run_manifest') as runner:
                services, manifest = build_services(args, 'execution')
                self.assertEqual(services.publisher_workers, 0)
                fixture = self.services()
                for field in ('download', 'validate', 'clean', 'join', 'load', 'cumulative',
                              'prepare_request', 'record_post_load', 'close'):
                    setattr(services, field, getattr(fixture, field))
                services.prepare_request.return_value = SimpleNamespace(evaluation_config={})
                def loaded(*_):
                    memory.return_value = at_dispatch*gib
                    return {'committed': True, 'batch_id': 'practice', 'counts': []}
                services.load.side_effect = loaded

                def fitted(_manifest, _request, output, *, workers):
                    self.assertEqual(workers, 2)
                    output.mkdir()
                    report = training_report()
                    report['tasks'] = [
                        {'task_id': t['id'], 'mandatory': True, 'seconds': .01,
                         'result': {'status': 'success', 'student_id': t['student_id']}}
                        for t in _manifest['tasks']]
                    report['execution'] = {}
                    return report
                runner.side_effect = fitted
                services.log_model = fixture.log_model
                with tempfile.TemporaryDirectory() as folder:
                    if initial == 5:
                        with self.assertRaises(ManifestError):
                            run_pipeline(URLS, 'practice', 'execution', folder, services, manifest)
                        services.load.assert_not_called()
                        runner.assert_not_called()
                    else:
                        result = run_pipeline(URLS, 'practice', 'execution', folder, services, manifest)
                        services.load.assert_called_once()
                        self.assertTrue(result['data_committed'])
                        if at_dispatch == 5:
                            runner.assert_not_called()
                            services.log_model.assert_not_called()
                            self.assertEqual(result['post_load_state'], 'failed')
                        else:
                            runner.assert_called_once()
                            self.assertEqual(result['status'], 'success')

    def test_three_training_slots_preserve_the_publisher_and_inner_worker_budget(self):
        gib = 1024 ** 3
        with patch('src.ml.runner.available_cpus', return_value=28), patch(
                'src.ml.runner.available_memory') as memory, patch.dict(
                    os.environ, {'SPBUY_MODEL_NATIVE_THREADS': '7'}):
            for available, expected in ((13, 3), (12, 2), (9, 2)):
                memory.return_value = available * gib
                admitted, budget = _outer_training_admission(3, 8, 2, 3)
                self.assertEqual(admitted, expected)
                self.assertEqual(budget['requested_memory_bytes'], 13 * gib)
                self.assertEqual(budget['available_memory_bytes'], available * gib)
        manifest = load_manifest(Path('config/model_tasks.yaml'))
        dispatch = sorted(manifest['tasks'], key=lambda task: -task.get('dispatch_priority', 0))
        self.assertEqual([t['id'] for t in dispatch[:2]], ['titus-v2', 'shajesh-v2'])
        self.assertEqual(manifest['tasks'][0]['id'], 'veron-v1')
        self.assertEqual(len([t for t in dispatch if t['mandatory']]), 8)

    def test_spawn_transport_failure_defers_queued_tasks(self):
        services = self.services()
        services.log_model = unavailable_publisher
        services.publisher_workers = 1
        services.prepare_request.return_value = SimpleNamespace(
            evaluation_config={'selection_reference': 'synthetic-selection'})
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)

            def train(_manifest, _request, _output, *, on_complete, on_idle):
                report = training_report()
                for task in report['tasks']:
                    task['result']['fixture'] = directory
                    on_complete(task)
                return report

            services.train.side_effect = train
            report = run_pipeline(URLS, 'practice', 'execution', root, services, MANIFEST)
            first, second = report['models']
            self.assertTrue((root / 'one.started').exists())
            self.assertFalse((root / 'two.started').exists())
            self.assertEqual(first['logging_identity'], 'same-on-retry')
            self.assertEqual(first['logging_status'], 'failure')
            self.assertEqual(second['logging_status'], 'pending')
            self.assertEqual(second['training_status'], 'success')
            self.assertEqual(report['post_load_state'], 'failed')

    def test_spawn_publication_overlaps_training_and_isolates_failure(self):
        services = self.services()
        services.publisher_workers = 2
        services.log_model = synchronized_publisher
        ids = ['one', 'two', 'three', 'four', 'five', 'six', 'seven', 'eight']
        manifest = {'tasks': [{'id': name, 'mandatory': True} for name in ids]}
        services.prepare_request.return_value = SimpleNamespace(
            evaluation_config={'selection_reference': 'synthetic-selection'})

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)

            def train(_manifest, _request, _output, *, on_complete, on_idle):
                tasks = []
                for name in ids:
                    (root / f'{name}.fit').write_text(name)
                    tasks.append({'task_id': name, 'mandatory': True, 'seconds': .01,
                                  'result': {'status': 'success', 'student_id': name,
                                             'fixture': directory}})
                for task in (tasks[1], tasks[0], tasks[1]):
                    on_complete(task)
                try:
                    deadline = time.monotonic() + 20
                    while not all((root / f'{n}.started').exists() for n in ids[:2]):
                        on_idle()
                        if time.monotonic() > deadline:
                            self.fail('Both publishers must start before remaining fit callbacks')
                        time.sleep(.02)
                finally:
                    (root / 'release').touch()
                for task in tasks[2:]:
                    on_complete(task)
                return {**training_report(), 'tasks': tasks}

            services.train.side_effect = train
            report = run_pipeline(URLS, 'practice', 'execution', root, services, manifest)
            self.assertEqual([m['task_id'] for m in report['models']], ids)
            self.assertEqual([m['training_status'] for m in report['models']], ['success'] * 8)
            self.assertEqual([m['run_id'] for m in report['models']],
                             ['run-one', None, *(f'run-{n}' for n in ids[2:])])
            self.assertTrue((root / 'execution' / 'publication-eight.json').exists())
            self.assertEqual(report['status'], 'failure')
            self.assertTrue(report['data_committed'])
            self.assertNotEqual(report['post_load_state'], 'done')

    def test_publisher_admission_respects_training_slots_threads_and_memory(self):
        gib = 1024 ** 3
        with patch('src.ml.runner.available_cpus', return_value=16), patch(
                'src.ml.runner.available_memory', return_value=8 * gib), patch.dict(
                    os.environ, {'SPBUY_MODEL_NATIVE_THREADS': '7'}):
            self.assertEqual(_publisher_budget(2, 2, 8), 2)
            self.assertEqual(_publisher_budget(0, 2, 8), 0)
        with patch('src.ml.runner.available_cpus', return_value=14), patch(
                'src.ml.runner.available_memory', return_value=8 * gib), patch.dict(
                    os.environ, {'SPBUY_MODEL_NATIVE_THREADS': '7'}):
            self.assertEqual(_publisher_budget(2, 2, 8), 0)
        with patch('src.ml.runner.available_cpus', return_value=16), patch(
                'src.ml.runner.available_memory', return_value=7 * gib), patch.dict(
                    os.environ, {'SPBUY_MODEL_NATIVE_THREADS': '7'}):
            self.assertEqual(_publisher_budget(2, 2, 8), 1)

    def services(self):
        downloaded = SimpleNamespace(files={name: SimpleNamespace(rows=2, bytes=20, sha256='a'*64)
                                             for name in URLS})
        validation = SimpleNamespace(fatal=False, summary=lambda: {'status': 'pass', 'stop_reason': None})
        cleaned = SimpleNamespace()
        joined = SimpleNamespace(labelled=pd.DataFrame({'is_fraud': [0, 1]}),
                                  fingerprint='fixture', report=pd.DataFrame({'rows': [2]}))
        return Services(download=MagicMock(return_value=downloaded),
            validate=MagicMock(return_value=validation),
            clean=MagicMock(return_value=(cleaned, pd.DataFrame({'retained': [2]}), None)),
            join=MagicMock(return_value=joined),
            load=MagicMock(return_value={'committed': True, 'batch_id': 'practice', 'counts': []}),
            cumulative=MagicMock(return_value=(pd.DataFrame(), 'synthetic', {'rows': 2})),
            prepare_request=MagicMock(return_value='fixture-request'),
            train=MagicMock(return_value=training_report()),
            log_model=MagicMock(side_effect=lambda r, c: {'status': 'success', 'run_id': 'run-'+c['task_id']}),
            record_post_load=MagicMock(), close=MagicMock())

    def run_case(self, services, prepare_only=False):
        with tempfile.TemporaryDirectory() as folder:
            report = run_pipeline(URLS, 'practice', 'execution', folder, services,
                                  deepcopy(MANIFEST), prepare_only)
            saved = json.loads((Path(folder) / 'execution/summary.json').read_text())
            self.assertEqual(saved, report)
            self.assertNotIn('private-test', json.dumps(report))
            for stage in report['stages']:
                path = Path(folder) / 'execution' / (stage['stage'] + '.json')
                if path.exists():
                    self.assertEqual(json.loads(path.read_text())['status'], stage['status'])
            return report

    def test_full_test_double_success_and_explicit_prepare_only(self):
        services = self.services()
        report = self.run_case(services)
        self.assertEqual(report['status'], 'success')
        self.assertTrue(report['data_committed'])
        self.assertEqual(len(report['models']), 2)
        services.close.assert_called_once()
        services = self.services()
        prepared = self.run_case(services, True)
        self.assertEqual(prepared['status'], 'prepared')
        self.assertFalse(prepared['data_committed'])
        services.load.assert_not_called(); services.train.assert_not_called()
        services.log_model.assert_not_called()

    def test_promotion_pause_is_recorded_while_training_and_logging_continue(self):
        services=self.services()
        gate={'promotion_allowed':False,'triggers':['VALIDATION_REUSE_LIMIT'],'selection_round':5}
        services.train.return_value['promotion_gate']=gate
        services.train.return_value['reference_dataset_version']='b'*64
        report=self.run_case(services)
        self.assertEqual(report['status'],'success')
        detail=next(s['detail'] for s in report['stages'] if s['stage']=='training')
        self.assertEqual(detail['promotion_gate'],gate)
        for call in services.log_model.call_args_list:
            self.assertEqual(call.args[1]['promotion_gate'],gate)
            self.assertEqual(call.args[1]['reference_dataset_version'],'b'*64)

    def test_each_fatal_data_or_database_failure_stops_downstream(self):
        names = ['download', 'validate', 'clean', 'join', 'load', 'cumulative']
        for index, name in enumerate(names):
            with self.subTest(stage=name):
                services = self.services()
                getattr(services, name).side_effect = RuntimeError('private-test')
                report = self.run_case(services)
                self.assertEqual(report['status'], 'failure')
                self.assertEqual(len(report['models']), 2)
                services.train.assert_not_called(); services.log_model.assert_not_called()
                for later in names[index+1:]:
                    getattr(services, later).assert_not_called()
                if name == 'cumulative':
                    self.assertTrue(report['data_committed'])
                if name == 'load':
                    self.assertIsNone(report['data_committed'])

    def test_fatal_validation_flag_prevents_cleaning_and_rds(self):
        services = self.services(); services.validate.return_value.fatal = True
        self.assertEqual(self.run_case(services)['status'], 'failure')
        services.clean.assert_not_called(); services.load.assert_not_called()

    def test_unconfirmed_or_wrong_batch_commit_does_not_fetch_or_train(self):
        for receipt in [{'committed': False, 'batch_id': 'practice'},
                        {'committed': True, 'batch_id': 'wrong'}]:
            services = self.services(); services.load.return_value = receipt
            report = self.run_case(services)
            self.assertEqual(report['status'], 'failure')
            services.cumulative.assert_not_called(); services.train.assert_not_called()

    def test_one_training_failure_still_logs_other_success(self):
        services = self.services(); trained = training_report()
        trained['tasks'][0]['result']['status'] = 'failure'
        trained['status'] = 'failure'; services.train.return_value = trained
        report = self.run_case(services)
        self.assertEqual(report['status'], 'failure')
        self.assertTrue(report['data_committed'])
        self.assertEqual([m['logging_status'] for m in report['models']], ['skipped', 'success'])
        services.log_model.assert_called_once()
        self.assertEqual(report['models'][1]['run_id'], 'run-two')

    def test_cli_runs_shared_manifest_runner_after_commit_with_demo_models(self):
        manifest = load_manifest(Path('config/model_tasks_demo.yaml'))
        services = self.services()
        events = []

        def load(*_):
            events.append('commit')
            return {'committed': True, 'batch_id': 'practice', 'counts': []}

        def prepare(_, folder):
            events.append('prepare training')
            return example_request(folder / 'models')

        services.load.side_effect = load
        services.prepare_request.side_effect = prepare
        services.train.side_effect = run_manifest
        with tempfile.TemporaryDirectory() as folder:
            args = ['--batch-id', 'practice', '--output-root', folder,
                    '--evaluation-config', 'unused', '--reference-dir', 'unused']
            for name, url in URLS.items():
                args += [f'--{name}-url', url]
            output = StringIO()
            with patch('src.etl.main.build_services', return_value=(services, manifest)), redirect_stdout(output):
                self.assertEqual(main(args), 1)
        report = json.loads(output.getvalue())
        self.assertEqual(events, ['commit', 'prepare training'])
        self.assertTrue(report['data_committed'])
        self.assertEqual([m['training_status'] for m in report['models']], ['success', 'failure', 'success'])
        self.assertEqual([m['logging_status'] for m in report['models']], ['success', 'skipped', 'success'])

    def test_logging_failure_keeps_commit_and_attempts_remaining_models(self):
        services = self.services()
        services.log_model.side_effect = [RuntimeError('private-test'), {'status': 'success', 'run_id': 'run-two'}]
        report = self.run_case(services)
        self.assertEqual(report['status'], 'failure')
        self.assertTrue(report['data_committed'])
        self.assertEqual(services.log_model.call_count, 2)
        self.assertEqual([m['logging_status'] for m in report['models']], ['failure', 'success'])
        self.assertEqual(services.record_post_load.call_args_list,
                         [call('practice', 'pending', 'execution'), call('practice', 'failed', 'execution')])

    def test_confirmed_transport_outage_leaves_later_publications_pending(self):
        from src.ml.tracking import TrackingError
        error = TrackingError('TRACKING_TRANSPORT_UNAVAILABLE')
        error.logging_identity = 'first-key'
        services = self.services()
        services.log_model.side_effect = error
        with patch('src.ml.tracking._inputs', return_value=(None, None, None, None, 'second-key')):
            report = self.run_case(services)
        self.assertEqual(report['status'], 'failure')
        self.assertTrue(report['data_committed'])
        self.assertEqual(report['post_load_state'], 'failed')
        services.log_model.assert_called_once()
        self.assertEqual([m['logging_status'] for m in report['models']], ['failure', 'pending'])
        self.assertEqual([m['logging_identity'] for m in report['models']], ['first-key', 'second-key'])

    def test_missing_model_outcome_or_unverified_run_is_not_success(self):
        services = self.services(); services.train.return_value['tasks'].pop()
        self.assertEqual(self.run_case(services)['status'], 'failure')
        services.log_model.assert_not_called()
        services = self.services(); services.log_model.side_effect = None
        services.log_model.return_value = {'status': 'success'}
        self.assertEqual(self.run_case(services)['status'], 'failure')

    def test_post_load_record_failure_is_retained_and_does_not_undo_commit(self):
        services = self.services()
        services.record_post_load.side_effect = [None, RuntimeError('private-test')]
        report = self.run_case(services)
        self.assertTrue(report['data_committed'])
        self.assertEqual(report['status'], 'failure')
        self.assertEqual(report['post_load_record'], 'failed')
        self.assertEqual(report['post_load_state'], 'pending')

    def test_cli_exits_nonzero_on_failures_or_unfinished_post_load_record(self):
        for failed_stage in ('validate', 'clean', 'load', 'training', 'logging', 'post_load'):
            with self.subTest(failed_stage=failed_stage), tempfile.TemporaryDirectory() as folder:
                services = self.services()
                if failed_stage == 'training':
                    services.train.return_value['tasks'][0]['result']['status'] = 'failure'
                elif failed_stage == 'logging':
                    services.log_model.side_effect = [RuntimeError('private-test'), {'status': 'success', 'run_id': 'two'}]
                elif failed_stage == 'post_load':
                    services.record_post_load.side_effect = [None, RuntimeError('private-test')]
                else:
                    getattr(services, failed_stage).side_effect = RuntimeError('private-test')
                args = ['--batch-id', 'practice', '--output-root', folder,
                        '--evaluation-config', 'unused', '--reference-dir', 'unused']
                for name, url in URLS.items():
                    args += [f'--{name}-url', url]
                output = StringIO()
                with patch('src.etl.main.build_services', return_value=(services, MANIFEST)), redirect_stdout(output):
                    self.assertEqual(main(args), 1)
                report = json.loads(output.getvalue())
                self.assertEqual(report['status'], 'failure')
                if failed_stage in ('validate', 'clean', 'load'):
                    services.train.assert_not_called()
                else:
                    self.assertTrue(report['data_committed'])
                    self.assertEqual(report['models'][1]['logging_status'], 'success')
                if failed_stage == 'post_load':
                    self.assertEqual(report['post_load_record'], 'failed')
                self.assertNotIn('private-test', output.getvalue())

    def test_missing_adapters_fail_before_download_and_existing_run_is_preserved(self):
        services = self.services(); services.log_model = None
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaises(ValueError):
                run_pipeline(URLS, 'practice', 'execution', folder, services, MANIFEST)
            services.download.assert_not_called()
            services = self.services()
            (Path(folder) / 'execution').mkdir()
            with self.assertRaises(FileExistsError):
                run_pipeline(URLS, 'practice', 'execution', folder, services, MANIFEST)

    def test_guard_blocks_every_failed_prerequisite_and_wrong_commit(self):
        for name in ('validate', 'clean', 'join', 'load'):
            stages = {key: 'success' for key in ('validate', 'clean', 'join', 'load')}
            stages[name] = 'failure'
            prepare, run = MagicMock(), MagicMock()
            result = retrain_after_load(stages, {'committed': True, 'batch_id': 'practice'},
                'practice', MANIFEST, prepare, run, 'unused')
            self.assertEqual(result['status'], 'skipped')
            self.assertEqual(len(result['tasks']), 2)
            prepare.assert_not_called(); run.assert_not_called()
        prepare, run = MagicMock(), MagicMock()
        retrain_after_load({key: 'success' for key in ('validate', 'clean', 'join', 'load')},
            {'committed': True, 'batch_id': 'other'}, 'practice', MANIFEST, prepare, run, 'unused')
        prepare.assert_not_called(); run.assert_not_called()
        result = retrain_after_load({}, None, 'practice', MANIFEST, prepare, run, 'unused')
        self.assertEqual(result['status'], 'skipped')


if __name__ == '__main__':
    unittest.main()

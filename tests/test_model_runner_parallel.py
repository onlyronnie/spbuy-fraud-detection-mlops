"""Windows-compatible spawn checks with local infrastructure fixtures only."""
from concurrent.futures.process import BrokenProcessPool
import json
import multiprocessing
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from scripts.demo_training_contract import example_request
from src.ml import runner
from src.ml.runner import ManifestError, _execute_tasks, load_manifest, run_manifest, worker_count, execution_policy


def rendezvous(task, shared, _output_dir):
    if task['id'] != 'pending':
        shared.wait(timeout=30)
    if task['id'] == 'crash':
        os._exit(13)
    return {'task_id': task['id'], 'status': 'success'}


def unfinished(task, code):
    return {'task_id': task['id'], 'status': 'failure', 'error': code}


def child_settings():
    return os.getpid(), os.environ.get('OPENBLAS_NUM_THREADS')


def nested_fixture(task, shared, output_dir):
    import joblib

    if task['id'] != 'after':
        shared.wait(timeout=45)
    reservation = task.get('resource_reservation')
    result = {'task_id': task['id'], 'status': 'success'}
    if reservation:
        with joblib.parallel_config(backend='loky', inner_max_num_threads=1):
            result['children'] = joblib.Parallel(n_jobs=reservation['effective_inner_workers'])(
                joblib.delayed(child_settings)() for _ in range(6))
        if task['id'] == 'nested-fail':
            raise RuntimeError('fixture failure after child execution')
    return result


class ParallelRunnerTests(unittest.TestCase):
    def test_inner_reservation_counts_parent_and_children(self):
        task = {'inner_workers': 5}
        execution = {'native_threads': 4, 'available_cpus': 8, 'workers': 2}
        reserved = runner.reserve_inner_workers(task, execution, 20 * 1024**3)
        self.assertEqual(reserved['effective_inner_workers'], 3)
        self.assertEqual(reserved['reserved_cpu_threads'], 4)
        self.assertTrue(reserved['limited_by_cpu'])
        for memory in (None, 7 * 1024**3):
            fallback = runner.reserve_inner_workers(task, execution, memory)
            self.assertEqual(fallback['reserved_cpu_threads'], 1)
            self.assertEqual(fallback['effective_inner_workers'], 1)
            self.assertTrue(fallback['limited_by_memory'])

    def test_nested_budget_is_private_to_one_request_even_on_failure(self):
        seen = []
        def learner(request):
            seen.append(request.evaluation_config.get('model_workers'))
            raise RuntimeError('fixture failure')

        with tempfile.TemporaryDirectory() as folder, patch('src.ml.runner.resolve_entrypoint', return_value=learner):
            out = Path(folder)
            request = example_request(out)
            task = load_manifest(Path('config/model_tasks_demo.yaml'))['tasks'][0]
            nested = {**task, 'resource_reservation': {'effective_inner_workers': 2}}
            failed = runner._run_task(nested, request, out)
            another = runner._run_task(task, request, out)
        self.assertEqual(seen, [2, None])
        self.assertNotIn('model_workers', request.evaluation_config)
        self.assertEqual(failed['result']['error']['code'], 'TASK_EXCEPTION')
        self.assertEqual(another['result']['error']['code'], 'TASK_EXCEPTION')

    def test_inner_workers_are_pinned_to_titus_v2_with_one_parent_thread(self):
        manifest = load_manifest(Path('config/model_tasks.yaml'))
        task = next(t for t in manifest['tasks'] if t['id'] == 'titus-v2')
        for jobs, cap in ((6, 1), (True, 1), (2, 2)):
            task.update(inner_workers=jobs, native_threads=cap)
            with self.assertRaises(ManifestError):
                runner.validate_manifest(manifest)

    def test_outer_spawn_with_bounded_loky_children(self):
        with multiprocessing.get_context('spawn').Manager() as manager, tempfile.TemporaryDirectory() as folder:
            tasks = [{'id': 'nested', 'inner_workers': 2, 'native_threads': 1}, {'id': 'independent'}]
            outcomes = []
            with (patch('src.ml.runner.available_memory', return_value=12 * 1024**3),
                  patch('src.ml.runner.available_cpus', return_value=8)):
                _execute_tasks(tasks, manager.Barrier(2), Path(folder), 2, nested_fixture,
                               outcomes.append, unfinished)
            by_id = {o['task_id']: o for o in outcomes}
            self.assertEqual(set(by_id), {'nested', 'independent'})
            parent = by_id['nested']['worker']['pid']
            self.assertTrue(by_id['nested']['children'])
            self.assertTrue(all(pid != parent and threads == '1'
                                for pid, threads in by_id['nested']['children']))
            self.assertNotIn('resource_reservation', tasks[0])

    def test_failure_after_inner_pool_preserves_remaining_task(self):
        with multiprocessing.get_context('spawn').Manager() as manager, tempfile.TemporaryDirectory() as folder:
            tasks = [{'id': 'nested-fail', 'inner_workers': 2, 'native_threads': 1},
                     {'id': 'independent'}, {'id': 'after'}]
            outcomes = []
            with (patch('src.ml.runner.available_memory', return_value=12 * 1024**3),
                  patch('src.ml.runner.available_cpus', return_value=8)):
                _execute_tasks(tasks, manager.Barrier(2), Path(folder), 2, nested_fixture,
                               outcomes.append, unfinished)
            by_id = {o['task_id']: o for o in outcomes}
            self.assertEqual(by_id['nested-fail']['error'], 'WORKER_TASK_FAILED')
            self.assertEqual(by_id['after']['status'], 'success')
            self.assertFalse(list(Path(folder).glob('.runner-input-*')))
    def test_worker_restores_native_limit_when_callback_raises(self):
        with (
            patch.object(runner, '_worker_threads', 2, create=True),
            patch.object(runner, '_worker_input', None, create=True),
            patch.object(runner, 'threadpool_limits') as thread_limit,
        ):
            def fail(*args):
                raise RuntimeError('fixture failure')

            with self.assertRaises(RuntimeError):
                runner._worker_task(fail, {'native_threads': 1}, None)

            thread_limit.assert_called_once_with(limits=1)
            error_type, _, _ = thread_limit.return_value.__exit__.call_args.args
            self.assertIs(error_type, RuntimeError)

    def test_spawn_cli_matches_serial_results_and_preserves_artifacts(self):
        manifest = load_manifest(Path('config/model_tasks_demo.yaml'))
        priority = manifest['tasks'][-1]
        priority.update(native_threads=1, dispatch_priority=10)
        with tempfile.TemporaryDirectory() as folder:
            manifest_path = Path(folder) / 'model_tasks.json'
            manifest_path.write_text(json.dumps(manifest), encoding='utf-8')
            serial_dir = Path(folder) / 'serial'
            serial = run_manifest(manifest, example_request(serial_dir), serial_dir, workers=1)
            parallel_dir = Path(folder) / 'spawn'
            result = subprocess.run([sys.executable, '-m', 'src.ml.runner', '--manifest', str(manifest_path),
                                     '--demonstration', '--workers', '2', '--output-dir', str(parallel_dir)],
                                    capture_output=True, text=True, timeout=90)
            self.assertEqual(result.returncode, 1, result.stderr)
            parallel = json.loads(result.stdout)
            self.assertEqual(json.loads((parallel_dir / 'summary.json').read_text()), parallel)
            self.assertEqual(parallel['execution']['start_method'], 'spawn')
            self.assertEqual(parallel['execution']['native_threads'], parallel['execution']['available_cpus'] // 2)
            self.assertGreater(parallel['execution']['input_serialized_bytes'], 0)
            self.assertEqual(parallel['execution']['dispatch_order'][0], priority['id'])
            self.assertEqual(parallel['tasks'][-1]['native_threads'], 1)
            self.assertIsNone(serial['tasks'][-1]['native_threads'])
            self.assertFalse(list(parallel_dir.glob('.runner-input-*')))
            for expected, measured in zip(serial['tasks'], parallel['tasks'], strict=True):
                self.assertEqual(expected['task_id'], measured['task_id'])
                self.assertEqual(expected['result']['status'], measured['result']['status'])
                self.assertEqual(expected['result']['metrics'], measured['result']['metrics'])
                self.assertEqual(expected['result']['error'], measured['result']['error'])
                self.assertEqual(json.loads((parallel_dir / f"{measured['task_id']}.json").read_text()), measured)
                artifact = measured['result']['artifact']
                if artifact:
                    self.assertEqual(expected['result']['artifact']['sha256'], artifact['sha256'])
                    self.assertIn(parallel_dir / measured['task_id'], Path(artifact['path']).parents)

    def test_missing_entrypoint_does_not_skip_following_task(self):
        manifest = load_manifest(Path('config/model_tasks_demo.yaml'))
        manifest['tasks'][1]['entrypoint'] = 'scripts.demo_model_runner:missing'
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / 'out'
            result = run_manifest(manifest, example_request(target), target, workers=2)
        self.assertEqual(result['status'], 'failure')
        self.assertEqual(result['tasks'][1]['result']['error']['code'], 'ENTRYPOINT_UNAVAILABLE')
        self.assertEqual(result['tasks'][2]['result']['status'], 'success')

    def test_two_processes_rendezvous_without_timing_assertion(self):
        with multiprocessing.get_context('spawn').Manager() as manager, tempfile.TemporaryDirectory() as folder:
            results = []
            _execute_tasks([{'id': 'first'}, {'id': 'second'}], manager.Barrier(2),
                           Path(folder), 2, rendezvous, results.append, unfinished)
            self.assertEqual({result['status'] for result in results}, {'success'})
            self.assertEqual(len({result['worker']['pid'] for result in results}), 2)

    def test_worker_crash_retains_complete_report(self):
        with multiprocessing.get_context('spawn').Manager() as manager, tempfile.TemporaryDirectory() as folder:
            results = []
            _execute_tasks([{'id': name} for name in ('crash', 'inflight', 'pending')],
                           manager.Barrier(2), Path(folder), 2,
                           rendezvous, results.append, unfinished)
            by_id = {result['task_id']: result for result in results}
            self.assertEqual(set(by_id), {'crash', 'inflight', 'pending'})
            self.assertEqual(len(results), 3)
            self.assertEqual(by_id['crash']['error'], 'WORKER_POOL_BROKEN')

    def test_pool_rejecting_dispatch_marks_unsubmitted_tasks(self):
        with tempfile.TemporaryDirectory() as folder, patch('src.ml.runner.ProcessPoolExecutor') as pool:
            pool.return_value.__enter__.return_value.submit.side_effect = BrokenProcessPool()
            results = []
            _execute_tasks([{'id': 'first'}, {'id': 'pending'}], None, Path(folder), 2,
                           rendezvous, results.append, unfinished)
        self.assertEqual({result['task_id']: result['error'] for result in results},
                         {'first': 'TASK_NOT_STARTED', 'pending': 'TASK_NOT_STARTED'})

    def test_worker_count_rejects_invalid_values(self):
        for value in (False, 0, -1, '1.5', 'all'):
            with self.subTest(value=value), self.assertRaises(ManifestError):
                worker_count(value)
        self.assertEqual(worker_count(2), 2)

    def test_manifest_rejects_invalid_task_resource_fields(self):
        for key, value in (('native_threads', 0), ('native_threads', True),
                           ('dispatch_priority', -1), ('dispatch_priority', '2')):
            with self.subTest(key=key, value=value), self.assertRaises(ManifestError):
                manifest = load_manifest(Path('config/model_tasks_demo.yaml'))
                manifest['tasks'][0][key] = value
                runner.validate_manifest(manifest)

    def test_serial_preserves_native_library_defaults(self):
        with tempfile.TemporaryDirectory() as folder, patch('src.ml.runner.threadpool_limits') as limit:
            out = Path(folder) / 'serial'
            report = run_manifest(load_manifest(Path('config/model_tasks_demo.yaml')),
                                  example_request(out), out, workers=1)
        limit.assert_not_called()
        self.assertIsNone(report['execution']['native_threads'])

    def test_process_cpu_budget_and_override(self):
        with patch('src.ml.runner.available_cpus', return_value=7):
            self.assertEqual(execution_policy(4, 8)['native_threads'], 1)
            self.assertEqual(execution_policy(20, 8)['workers'], 7)
            with patch.dict(os.environ, {'SPBUY_MODEL_NATIVE_THREADS': '2'}):
                self.assertEqual(execution_policy(2, 8)['native_threads'], 2)
                with self.assertRaises(ManifestError):
                    execution_policy(4, 8)
                with self.assertRaises(ManifestError):
                    execution_policy(1, 8)

from copy import deepcopy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from scripts.demo_model_runner import success
from scripts.demo_training_contract import example_request
from src.ml.models import elan_v1, elan_v2
from src.ml.runner import ManifestError, load_input_bundle, load_manifest, run_manifest, validate_manifest
from tests.test_elan_v1 import request as elan_fixture_request


class RunnerTests(unittest.TestCase):
    def manifest(self):
        return load_manifest(Path('config/model_tasks_demo.yaml'))

    def run_case(self, mutation=None):
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder) / 'run'
            request = example_request(output)
            before_train = request.train.copy(deep=True)
            if mutation:
                def resolve(name):
                    return mutation if name.endswith(':failure') else success
                with patch('src.ml.runner.resolve_entrypoint', side_effect=resolve):
                    report = run_manifest(self.manifest(), request, output)
            else:
                report = run_manifest(self.manifest(), request, output)
            self.assertTrue(request.train.equals(before_train))
            self.assertEqual(len(report['tasks']), 3)
            self.assertEqual(report['tasks'][-1]['result']['status'], 'success')
            self.assertEqual(report['status'], 'failure')
            self.assertEqual(json.loads((output / 'summary.json').read_text())['status'], 'failure')
            self.assertTrue(all((output / f"{t['task_id']}.json").exists() for t in report['tasks']))
            return report

    def test_forced_failure_retains_every_result_and_keeps_running(self):
        report = self.run_case()
        self.assertEqual([t['result']['status'] for t in report['tasks']], ['success', 'failure', 'success'])
        self.assertTrue(all(t['seconds'] >= 0 for t in report['tasks']))

    def test_completion_callback_sees_only_validated_persisted_successes(self):
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder) / 'run'
            completed = []

            def callback(outcome):
                task_id = outcome['task_id']
                self.assertEqual(json.loads((output / f'{task_id}.json').read_text()), outcome)
                self.assertTrue(Path(outcome['result']['artifact']['path']).is_file())
                self.assertFalse((output / 'summary.json').exists())
                completed.append(task_id)

            report = run_manifest(self.manifest(), example_request(output), output,
                                  workers=1, on_complete=callback)
            self.assertEqual(completed, [t['task_id'] for t in report['tasks']
                                         if t['result']['status'] == 'success'])
            self.assertEqual(len(completed), 2)

    def test_exception_text_is_not_disclosed_and_later_task_runs(self):
        def fail(request):
            raise RuntimeError('password=private-example customer=private-row')
        report = self.run_case(fail)
        self.assertNotIn('private-example', json.dumps(report))
        self.assertEqual(report['tasks'][1]['result']['error']['code'], 'TASK_EXCEPTION')

    def test_system_exit_does_not_skip_later_independent_task(self):
        def fail(request):
            raise SystemExit(5)
        self.run_case(fail)

    def test_wrong_result_identity_and_hash_are_rejected(self):
        def identity(request):
            result = success(request)
            result['student_id'] = 'other'
            return result
        self.assertEqual(self.run_case(identity)['tasks'][1]['result']['error']['code'], 'INVALID_TASK_RESULT')
        def bad_hash(request):
            result = success(request)
            result['artifact']['sha256'] = 'a' * 64
            return result
        self.assertEqual(self.run_case(bad_hash)['tasks'][1]['result']['error']['code'], 'INVALID_TASK_RESULT')

    def test_wrong_confusion_counts_and_input_mutation_are_rejected(self):
        def counts(request):
            result = success(request)
            result['metrics']['true_positives'] += 1
            return result
        self.assertEqual(self.run_case(counts)['tasks'][1]['result']['error']['code'], 'INVALID_TASK_RESULT')
        def mutation(request):
            request.train.loc[0, 'order_value'] = 1e9
            return success(request)
        self.assertEqual(self.run_case(mutation)['tasks'][1]['result']['error']['code'], 'INVALID_TASK_RESULT')

    def test_import_failure_is_reported_without_skipping_other_tasks(self):
        def resolve(name):
            if name.endswith(':failure'):
                raise ModuleNotFoundError('unavailable')
            return success
        with tempfile.TemporaryDirectory() as folder, patch('src.ml.runner.resolve_entrypoint', side_effect=resolve):
            out = Path(folder) / 'run'
            report = run_manifest(self.manifest(), example_request(out), out)
        self.assertEqual(report['tasks'][1]['result']['error']['code'], 'ENTRYPOINT_UNAVAILABLE')
        self.assertEqual(report['tasks'][2]['result']['status'], 'success')

    def test_optional_failure_does_not_fail_overall_but_is_retained(self):
        manifest = self.manifest()
        manifest['tasks'][1]['mandatory'] = False
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder) / 'run'
            report = run_manifest(manifest, example_request(out), out)
        self.assertEqual(report['status'], 'success')
        self.assertEqual(report['tasks'][1]['result']['status'], 'failure')

    def test_manifest_only_extension_runs_new_version(self):
        manifest = self.manifest()
        task = deepcopy(manifest['tasks'][0])
        task.update(id='new-version', stage='v3', model_version='dummy-v3')
        manifest['tasks'].append(task)
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder) / 'run'
            report = run_manifest(manifest, example_request(out), out)
        self.assertEqual(report['tasks'][3]['result']['model_version'], 'dummy-v3')
        self.assertEqual(report['tasks'][3]['result']['status'], 'success')

    def test_production_roster_and_manifest_validation(self):
        manifest = load_manifest(Path('config/model_tasks.yaml'))
        slots = {(task['student_id'], task['stage']) for task in manifest['tasks']}
        self.assertTrue({(owner, stage) for owner in ('veron', 'elan', 'titus', 'shajesh')
                         for stage in ('v1', 'v2')} <= slots)
        self.assertEqual(len({task['id'] for task in manifest['tasks']}), len(manifest['tasks']))
        self.assertTrue(all(task['mandatory'] for task in manifest['tasks']))
        bad = deepcopy(manifest)
        bad['tasks'] = [task for task in bad['tasks']
                        if (task['student_id'], task['stage']) != ('shajesh', 'v2')]
        with self.assertRaises(ManifestError):
            validate_manifest(bad)
        bad = deepcopy(manifest)
        optional = deepcopy(bad['tasks'][0])
        optional.update(id='optional-v2', model_version='contributed-v2', stage='v2', mandatory=False)
        bad['tasks'].append(optional)
        with self.assertRaisesRegex(ManifestError, 'must be mandatory'):
            validate_manifest(bad)
        for change in [dict(id='../unsafe'), dict(mandatory='false'),
                       dict(entrypoint='os:system'), dict(stage='latest')]:
            bad = self.manifest(); bad['tasks'][0].update(change)
            with self.assertRaises(ManifestError):
                validate_manifest(bad)
        bad = self.manifest(); bad['tasks'].append(bad['tasks'][0])
        with self.assertRaises(ManifestError):
            validate_manifest(bad)

    def test_production_runner_executes_both_integrated_elan_models_on_synthetic_data(self):
        manifest = load_manifest(Path('config/model_tasks.yaml'))
        elan = {task['id']: task for task in manifest['tasks'] if task['student_id'] == 'elan'}
        for model, stage in ((elan_v1, 'v1'), (elan_v2, 'v2')):
            task = elan[f'elan-{stage}']
            self.assertEqual(task['model_version'], model.MODEL_VERSION)
            self.assertEqual(task['entrypoint'], f'{model.__name__}:train')

        # Keep this test independent of future integrations of other model PRs.
        for task in manifest['tasks']:
            if task['student_id'] != 'elan':
                task.pop('inner_workers', None)
                task.update(model_version=f"fixture-{task['stage']}", entrypoint='src.ml.models.absent:train')
        next(task for task in manifest['tasks'] if task['id'] == 'shajesh-v2').update(
            model_version='unassigned', entrypoint=None)

        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder) / 'run'
            report = run_manifest(manifest, elan_fixture_request(out), out)
        outcomes = {task['task_id']: task['result'] for task in report['tasks']}
        self.assertEqual(report['status'], 'failure')
        self.assertEqual(set(outcomes), {task['id'] for task in manifest['tasks']})
        self.assertEqual(outcomes['veron-v1']['error']['code'], 'ENTRYPOINT_UNAVAILABLE')
        self.assertEqual(outcomes['shajesh-v2']['error']['code'], 'IMPLEMENTATION_MISSING')
        self.assertEqual(outcomes['elan-v1']['status'], 'success')
        self.assertEqual(outcomes['elan-v2']['status'], 'success')

    def test_yaml_duplicate_keys_are_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'manifest.yaml'
            path.write_text('schema_version: 1\nschema_version: 1\nmode: demonstration\ntasks: []')
            with self.assertRaises(ManifestError):
                load_manifest(path)

    def test_existing_execution_and_demo_production_mismatch_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaises(FileExistsError):
                run_manifest(self.manifest(), example_request(folder), folder)
            with self.assertRaises(ManifestError):
                run_manifest(load_manifest(Path('config/model_tasks.yaml')), example_request(folder), folder)

    def test_cli_returns_failure_and_retains_last_success(self):
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder) / 'cli'
            result = subprocess.run([sys.executable, '-m', 'src.ml.runner', '--manifest',
                'config/model_tasks_demo.yaml', '--demonstration', '--output-dir', str(output)],
                capture_output=True, text=True, timeout=60)
            self.assertEqual(result.returncode, 1, result.stderr)
            report = json.loads(result.stdout)
            self.assertEqual(report['tasks'][-1]['result']['status'], 'success')

    def test_artifact_outside_own_task_and_non_json_extra_are_failures(self):
        def borrowed(request):
            result = success(request)
            old = Path(result['artifact']['path'])
            outside = request.artifact_dir.parent / 'borrowed.joblib'
            outside.write_bytes(old.read_bytes())
            result['artifact']['path'] = str(outside)
            return result
        self.assertEqual(self.run_case(borrowed)['tasks'][1]['result']['error']['code'], 'INVALID_TASK_RESULT')
        def invalid_json(request):
            result = success(request)
            result['unsupported'] = object()
            return result
        self.assertEqual(self.run_case(invalid_json)['tasks'][1]['result']['status'], 'failure')

    def test_bundle_does_not_accept_final_test_and_detects_tampering(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            path = folder / 'bundle.json'
            path.write_text(json.dumps({'final_test': 'never opened'}))
            with self.assertRaisesRegex(ValueError, 'without final-test'):
                load_input_bundle(path, folder / 'out')
            source = folder / 'train.csv'
            source.write_text('tampered')
            path.write_text(json.dumps({'train': {'path': 'train.csv', 'sha256': 'a' * 64},
                'selection': {}, 'evaluation_config': {}, 'seed': 42, 'dataset_version': 'fixture'}))
            with self.assertRaisesRegex(ValueError, 'hash mismatch'):
                load_input_bundle(path, folder / 'out')


if __name__ == '__main__':
    unittest.main()

import json
import tempfile
import unittest
from pathlib import Path

from scripts.replay_etl_schedule import BASELINE_TASKS, STAGES, load_receipt, schedule


def receipt():
    stages = [{'stage': name, 'status': 'success', 'seconds': seconds, 'detail': {}}
              for name, seconds in zip(STAGES, (1, 1, 1, 1, 1, 10, 4, 2))]
    stages[6]['detail'] = {'partition_seconds': 2, 'tasks': [
        {'task_id': task, 'seconds': 4, 'status': 'success'} for task in sorted(BASELINE_TASKS)]}
    stages[7]['detail']['models'] = [
        {'task_id': task, 'logging_seconds': 1, 'training_status': 'success',
         'logging_status': 'success', 'run_id': f'run-{task}', 'model_uri': f'models:/{task}/1'}
        for task in sorted(BASELINE_TASKS)]
    return {'status': 'success', 'data_committed': True, 'post_load_state': 'done',
            'invocation': {'exit_code': 0, 'command_to_artifact_seconds': 99.0},
            'stages': stages}


class ReplayTests(unittest.TestCase):
    def load(self, data):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'r.json'
            path.write_text(json.dumps(data), encoding='utf-8')
            return load_receipt(path)

    def test_reads_stage_and_task_times(self):
        r = self.load(receipt())
        self.assertEqual((r['pre'], r['read'], r['partition']), (5, 10, 2))
        self.assertEqual(r['train'], dict.fromkeys(BASELINE_TASKS, 4))

    def test_accepts_compact_rehearsal_receipt(self):
        data = receipt()
        data['training'] = {'tasks': data['stages'][6]['detail'].pop('tasks')}
        data['models'] = data['stages'][7]['detail'].pop('models')
        self.assertEqual(self.load(data), self.load(receipt()))

    def test_serial_logging_after_training(self):
        # one worker: a ends at 4, b at 6; logs run 6-7 and 7-8
        self.assertEqual(schedule({'a': 4, 'b': 2}, {'a': 1, 'b': 1}, 1, 1, False), (6, 8))

    def test_overlapped_logging_hides_early_logs(self):
        # two workers: b ends at 2 and logs 2-3 while a trains; a ends at 4 and logs 4-5
        self.assertEqual(schedule({'a': 4, 'b': 2}, {'a': 1, 'b': 1}, 2, 1, True), (4, 5))

    def test_mismatched_tasks_are_rejected(self):
        data = receipt()
        data['stages'][7]['detail']['models'].append({
            **data['stages'][7]['detail']['models'][0], 'task_id': 'elan-v3'})
        with self.assertRaisesRegex(ValueError, 'Training and logging tasks differ'):
            self.load(data)

    def test_rejects_failed_and_incomplete_receipts(self):
        for name, corrupt in (
            ('failed invocation', lambda data: data['invocation'].update(exit_code=1)),
            ('incomplete post-load', lambda data: data.update(post_load_state='failed')),
            ('failed logging stage', lambda data: data['stages'][7].update(status='failure')),
            ('failed fit', lambda data: data['stages'][6]['detail']['tasks'][0].update(status='failure')),
            ('failed publication', lambda data: data['stages'][7]['detail']['models'][0].update(logging_status='failure')),
            ('absent run', lambda data: data['stages'][7]['detail']['models'][0].update(run_id=None)),
            ('absent duration', lambda data: data['stages'][7]['detail']['models'][0].pop('logging_seconds')),
            ('missing stage', lambda data: data['stages'].pop()),
        ):
            with self.subTest(name=name):
                data = receipt()
                corrupt(data)
                with self.assertRaises(ValueError):
                    self.load(data)

    def test_rejects_matching_but_truncated_task_lists(self):
        data = receipt()
        data['stages'][6]['detail']['tasks'].pop()
        data['stages'][7]['detail']['models'].pop()
        with self.assertRaisesRegex(ValueError, 'every baseline model task'):
            self.load(data)


if __name__ == '__main__':
    unittest.main()

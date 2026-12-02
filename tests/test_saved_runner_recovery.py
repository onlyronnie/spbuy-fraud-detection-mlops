import math
import json
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from scripts.compare_saved_runner import metric_delta
from scripts.publish_saved_cumulative import BATCH, DATASET, SCHEMA, publish, reconcile, record_recovery
from src.ml.tracking import TrackingError


class SavedRunnerTests(unittest.TestCase):
    def setUp(self):
        self.metrics = dict(true_positives=8, false_positives=1, false_negatives=2,
                            true_negatives=9, precision=8/9, pr_auc=.35)

    def test_small_floating_drift_passes(self):
        changes = metric_delta(self.metrics, {**self.metrics, 'pr_auc': .35 + 6e-11})
        self.assertLess(changes['pr_auc'], 1e-9)

    def test_large_or_nonfinite_floating_drift_fails(self):
        for value in (.351, math.nan, math.inf):
            with self.subTest(value=value), self.assertRaises(ValueError):
                metric_delta(self.metrics, {**self.metrics, 'pr_auc': value})

    def test_counts_are_exact_and_integral(self):
        for count in (9, 8.0):
            with self.subTest(count=count), self.assertRaises(ValueError):
                metric_delta(self.metrics, {**self.metrics, 'true_positives': count})

    def test_remote_reconciliation_stops_partial_and_duplicate_runs(self):
        client = Mock()
        finished = SimpleNamespace(info=SimpleNamespace(status='FINISHED', lifecycle_stage='active'))
        client.search_runs.return_value = [finished]
        self.assertIs(reconcile(client, ['8'], 'key'), finished.info)
        initial = SimpleNamespace(info=SimpleNamespace(status='RUNNING', lifecycle_stage='active'))
        for matches in ([initial], [finished, finished]):
            client.search_runs.return_value = matches
            with self.assertRaisesRegex(TrackingError, 'REMOTE_HISTORY_REQUIRES_RECONCILIATION'):
                reconcile(client, ['8'], 'key')

    def test_recovery_rejects_missing_or_unverified_tasks_before_connecting(self):
        complete = [{'task': str(i), 'run_id': f'run-{i}', 'status': 'success', 'fresh_process_reload': True,
                     'metrics_verified': True, 'identity_verified': True, 'original_artifact_verified': True,
                     'logged_model_load_verified': True} for i in range(8)]
        for outcomes in (complete[:-1], [*complete[:-1], {**complete[-1], 'fresh_process_reload': False}]):
            with self.assertRaisesRegex(ValueError, 'All eight remote fits'):
                record_recovery(outcomes, 'fixture')

    def test_verified_retry_reuses_completed_remote_run_without_logging(self):
        client = Mock()
        client.get_experiment_by_name.return_value = SimpleNamespace(experiment_id='8')
        client.search_experiments.return_value = [SimpleNamespace(experiment_id='8')]
        client.search_runs.return_value = [SimpleNamespace(info=SimpleNamespace(
            status='FINISHED', lifecycle_stage='active', experiment_id='8', run_id='run'))]
        saved = {'task': 'titus-v2', 'run_id': 'run', 'status': 'success', 'logging_identity': 'key',
                 'artifact_sha256': 'fit', 'metrics_verified': True, 'identity_verified': True,
                 'original_artifact_verified': True, 'logged_model_load_verified': True, 'fresh_process_reload': True}
        with TemporaryDirectory() as tmp, patch('scripts.publish_saved_cumulative.log_model') as log:
            root = Path(tmp)
            (root/'shared_publication.json').write_text(json.dumps([saved]), encoding='utf-8')
            rows = publish(root, [({'artifact': {'sha256': 'fit'}}, {'task_id': 'titus-v2'}, 'key', .2)], client)
            self.assertTrue(rows[0]['reused_verified_receipt'])
            self.assertEqual(len(list(root.glob('shared_publication_attempt_*.json'))), 1)
            log.assert_not_called()

    def test_recovery_uses_checkout_config_and_appends_once(self):
        @dataclass
        class Settings:
            rds_db: str = 'unused'

        rows = [{'task': str(i), 'run_id': f'run-{i}', 'status': 'success', 'fresh_process_reload': True,
                 'metrics_verified': True, 'identity_verified': True, 'original_artifact_verified': True,
                 'logged_model_load_verified': True} for i in range(8)]
        pending = ('loaded', 'post_load retrain_and_log: pending')
        detail = 'verified saved execution fixture; eight shared model receipts'
        done = ('loaded', f'{pending[1]}\npost_load retrain_and_log: done ({detail})')
        with (
            patch('scripts.publish_saved_cumulative.load_settings', return_value=Settings()) as settings,
            patch('src.db.connection.get_engine') as engine,
            patch('src.etl.main._check_practice_target',
                  return_value='777aec7e20a6268364270dced7f212c9023d9fd2e2bdd402b3ec201c3586af1e'),
            patch('src.db.load.batch_state', side_effect=[pending, pending, done, done]),
            patch('src.db.training_data.load_training_data', return_value=(None, DATASET, None)) as read,
            patch('src.db.load.record_post_load') as record,
        ):
            self.assertFalse(record_recovery(rows, 'fixture')['already_recorded'])
            self.assertTrue(record_recovery(rows, 'fixture')['already_recorded'])
        settings.assert_called_with(Path.cwd()/'.env')
        self.assertEqual(engine.call_args.args[0].rds_db, SCHEMA)
        read.assert_called_once()
        record.assert_called_once_with(engine.return_value, BATCH, 'retrain_and_log', 'done', detail)

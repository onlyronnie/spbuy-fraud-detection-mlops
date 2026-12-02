"""Publish trusted saved cumulative fits and optionally record verified practice recovery."""

import argparse
from dataclasses import replace
import inspect
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
from urllib.parse import urlsplit

from scripts.compare_saved_runner import read_json, require, sha256, verified_tasks
from src.config import load_settings
from src.etl.main import _save
from src.ml.runner import load_manifest
from src.ml.tracking import TrackingError, _inputs, log_model


BATCH = 'practice_perf'
SCHEMA = 'spbuy_rehearsal_shajesh_20261128112838'
DATASET = 'base+practice_perf_n969872_447e327604d7'
EXPERIMENT = 'spbuy-etl-models'


def plan(root, evidence):
    measurement = read_json(root/'measurement.json')
    summary = read_json(root/'models'/'summary.json')
    committed = read_json(evidence)
    for name in ('revision', 'manifest_sha256', 'config_sha256', 'dataset_version',
                 'reference_sha256', 'partitions', 'references'):
        require(measurement[name] == committed[name], f'Saved evidence mismatch: {name}')
    require(summary['dataset_version'] == DATASET, 'Unexpected cumulative dataset')
    require(root.name == 'cumulative-practice-budgeted-20261129', 'Use the original execution directory name')
    revision = measurement['revision']
    require(revision == '4356c05c8df2420aefcbb4ae7c201ce1b0ad5d35', 'Unexpected saved source revision')
    changed = subprocess.run(['git', 'diff', '--quiet', revision, '--', 'src',
                              'config/model_tasks.yaml', 'config/model_evaluation.json'], check=False)
    require(changed.returncode == 0, 'Use the unchanged fitted source and configuration')
    manifest_path = Path('config/model_tasks.yaml')
    config_path = Path('config/model_evaluation.json')
    require(sha256(manifest_path) == measurement['manifest_sha256']
            and sha256(config_path) == measurement['config_sha256'], 'Manifest or evaluation hash mismatch')
    roster = load_manifest(manifest_path)['tasks']
    config = read_json(config_path)
    require(config['reference_sha256'] == summary['reference_sha256']
            and config['protocol_version'] == summary['protocol_version'], 'Configuration reference mismatch')
    tasks = verified_tasks(root, summary, measurement)
    require(len(tasks) == len(roster) == 8, 'All eight actual tasks required')
    planned = []
    for task, slot, measured, recorded in zip(tasks, roster, measurement['tasks'], committed['tasks'], strict=True):
        result = task['result']
        require(task['task_id'] == slot['id'] and task['entrypoint'] == slot['entrypoint']
                and result['student_id'] == slot['student_id']
                and result['model_version'] == slot['model_version'], 'Mandatory roster mismatch')
        context = {'batch_id': BATCH, 'execution_id': root.name, 'task_id': task['task_id'],
                   'seconds': task['seconds'], 'protocol_version': summary['protocol_version'],
                   'reference_sha256': summary['reference_sha256'], 'selection_reference': summary['selection_reference'],
                   'reference_dataset_version': config['dataset_version'], 'source_commit': revision}
        if slot['student_id'] == 'titus':
            # The artifact-only Titus wrapper saves parameters in a sibling receipt.
            sidecar = Path(result['artifact']['path']).with_name(f"titus_{slot['stage']}_metadata.json")
            metadata = read_json(sidecar)
            expected = {key: result[key] for key in (
                'student_id', 'model_version', 'dataset_version', 'contract_version', 'threshold')}
            expected.update(selection_metrics=result['metrics'], selection_reference=summary['selection_reference'],
                            reference_sha256=summary['reference_sha256'], seed=measurement['seed'],
                            cv_folds=measurement['cv_folds'],
                            rows={'train': measurement['partitions']['training'],
                                  'selection': measurement['partitions']['selection']})
            require(all(metadata[key] == value for key, value in expected.items()), 'Titus saved settings receipt differs')
            result = {**result, 'parameters': {key: metadata[key] for key in ('algorithm', 'settings',
                'features', 'threshold', 'threshold_rule', 'seed', 'cv_folds', 'minimum_recall')}}
        _, model, _, _, key = _inputs(result, context)
        verification = measured['verification']
        require(verification['hash'] == recorded['verification']['hash']
                and verification['threshold'] == recorded['verification']['threshold'] == model.threshold
                and verification['threshold_matches_receipt'] is True
                and verification['predictions_match_threshold'] is True, 'Saved threshold evidence mismatch')
        planned.append((result, context, key, float(model.threshold)))
    return planned


ORDERED_REVISION = '2b7f9e47e5963296a15ef18f787d29b781953615'
ORDERED_EXECUTION = '20261129T082446Z-32d33fad'
ORDERED_SCHEMA = 'spbuy_rehearsal_shajesh_20261129082159'


def plan_ordered(root, evidence):
    committed = read_json(evidence)
    invocation = committed['invocation']
    require(invocation['revision'] == ORDERED_REVISION and root.name == ORDERED_EXECUTION
            and committed['execution_id'] == ORDERED_EXECUTION
            and committed['data_committed'] is True and committed['post_load_state'] == 'failed',
            'Expected original committed ordered rehearsal')
    changed = subprocess.run(['git', 'diff', '--quiet', ORDERED_REVISION, '--', 'src',
                              'config/model_tasks.yaml', 'config/model_evaluation.json'], check=False)
    require(changed.returncode == 0, 'Use the exact fitted src and configuration')
    manifest = Path('config/model_tasks.yaml')
    policy = Path('config/model_evaluation.json')
    require(sha256(manifest) == invocation['manifest_sha256']
            and sha256(policy) == invocation['config_sha256'], 'Original configuration mismatch')
    config = read_json(policy)
    report = read_json(root / 'models' / 'summary.json')
    require(report['status'] == 'success' and report['demonstration'] is False
            and report['dataset_version'] == DATASET
            and report['selection_reference'] == config['selection_reference']
            and report['protocol_version'] == config['protocol_version']
            and report['reference_sha256'] == config['reference_sha256']
            and report['reference_dataset_version'] == config['dataset_version'],
            'Saved report identity differs')
    planned = []
    tasks = load_manifest(manifest)['tasks']
    identities = committed['remote_reconciliation']['log_keys']
    require(len(tasks) == len(identities) == 8, 'Expected eight identities')
    for task, slot, observed in zip(report['tasks'], tasks, committed['training']['tasks'], strict=True):
        result = task['result']
        task_id = slot['id']
        require(task_id == task['task_id'] == observed['task_id'] and task['mandatory'] is True
                and task['entrypoint'] == slot['entrypoint'] == observed['entrypoint']
                and task['seconds'] == observed['seconds'] and result['status'] == 'success'
                and result['student_id'] == slot['student_id']
                and result['model_version'] == slot['model_version']
                and result['dataset_version'] == DATASET
                and result['metrics'] == observed['aggregate_metrics']
                and result['artifact']['sha256'] == observed['sha256'], 'Saved model evidence differs')
        path = root / 'models' / task_id / Path(result['artifact']['path']).name
        require(path.resolve().is_relative_to((root / 'models' / task_id).resolve()),
                'Artifact outside its task directory')
        result = {**result, 'artifact': {**result['artifact'], 'path': str(path)}}
        context = {'batch_id': BATCH, 'execution_id': ORDERED_EXECUTION, 'task_id': task_id,
                   'seconds': task['seconds'], 'protocol_version': report['protocol_version'],
                   'reference_sha256': report['reference_sha256'],
                   'selection_reference': report['selection_reference'],
                   'reference_dataset_version': report['reference_dataset_version'],
                   'promotion_gate': report['promotion_gate']}
        _, model, _, _, key = _inputs(result, context)
        require(key == identities[task_id] and observed['own_threshold_predictions_exact'] is True,
                'Original replay identity or threshold evidence differs')
        planned.append((result, context, key, float(model.threshold)))
    return planned


def reconcile(client, experiment_ids, key):
    matches = client.search_runs(experiment_ids, filter_string=f"tags.etl_log_key = '{key}'", run_view_type=3)
    if not matches:
        return None
    if (len(matches) != 1 or matches[0].info.status != 'FINISHED'
            or matches[0].info.lifecycle_stage != 'active'):
        raise TrackingError('REMOTE_HISTORY_REQUIRES_RECONCILIATION')
    return matches[0].info


def _reload_original(path, threshold):
    verify = ('import joblib,sys; m=joblib.load(sys.argv[1]); '
              'sys.exit(not (callable(m.predict) and float(m.threshold)==float(sys.argv[2])))')
    subprocess.run([sys.executable, '-c', verify, str(path), str(threshold)], check=True,
                   timeout=45, capture_output=True)


def fresh_reload(client, receipt, threshold):
    with tempfile.TemporaryDirectory() as folder:
        path = Path(client.download_artifacts(receipt['run_id'], 'fitted/model.joblib', folder))
        require(sha256(path) == receipt['artifact_sha256'], 'Fresh reload artifact hash mismatch')
        _reload_original(path, threshold)


def publish(root, planned, client):
    experiment = client.get_experiment_by_name(EXPERIMENT)
    require(experiment is not None, 'Existing shared experiment required')
    experiment_ids = [e.experiment_id for e in client.search_experiments(view_type=3)]
    output = root/'shared_publication.json'
    previous = {}
    if output.exists():
        previous = {row['logging_identity']: row for row in read_json(output)}
        shutil.copyfile(output, root/f'shared_publication_attempt_{time.time_ns()}.json')
    outcomes = []
    # Original fitted revisions keep their logger and source bundle unchanged.
    combined_readback = 'verify_original' in inspect.signature(log_model).parameters
    for result, context, key, threshold in planned:
        tick = time.perf_counter()
        row = {'task': context['task_id'], 'logging_identity': key, 'status': 'failure'}
        try:
            existing = reconcile(client, experiment_ids, key)
            if existing is not None:
                row['run_id'] = existing.run_id
                require(existing.experiment_id == experiment.experiment_id, 'Run found in a different experiment')
            saved = previous.get(key, {})
            checks = ('metrics_verified', 'identity_verified', 'original_artifact_verified',
                      'logged_model_load_verified')
            if (existing is not None and saved.get('status') == 'success'
                    and saved.get('run_id') == existing.run_id and saved.get('task') == context['task_id']
                    and saved.get('artifact_sha256') == result['artifact']['sha256']
                    and all(saved.get(name) is True for name in (*checks, 'fresh_process_reload'))):
                row.update(saved, reused_verified_receipt=True)
            else:
                if combined_readback:
                    receipt = log_model(result, context,
                                        verify_original=lambda path: _reload_original(path, threshold))
                else:
                    receipt = log_model(result, context)
                require(receipt['status'] == 'success' and receipt['artifact_sha256'] == result['artifact']['sha256']
                        and all(receipt[name] is True for name in checks), 'Incomplete remote receipt')
                row.update(receipt, status='failure')
                if combined_readback:
                    require('original_fresh_process_reload' in receipt.get('phase_seconds', {}),
                            'Missing fresh-process reload evidence')
                else:
                    fresh_reload(client, receipt, threshold)
                row.update(status='success', fresh_process_reload=True)
        except TrackingError as error:
            row['error'] = str(error)
        except Exception:
            row['error'] = 'SAVED_PUBLICATION_VERIFICATION_FAILED'
        row['wall_seconds'] = round(time.perf_counter() - tick, 6)
        outcomes.append(row)
        # Keep prior completed entries available if interrupted during another attempt.
        previous.update({item['logging_identity']: item for item in outcomes})
        _save(output, list(previous.values()))
        print(json.dumps(row), flush=True)
    return outcomes


def record_recovery(outcomes, execution_id, *, ordered=False):
    from src.db.connection import get_engine
    from src.db.load import batch_state, record_post_load
    from src.db.training_data import load_training_data
    from src.etl.main import _check_practice_target

    require(not ordered or execution_id == ORDERED_EXECUTION, 'Unexpected ordered recovery execution')
    verified = ('fresh_process_reload', 'metrics_verified', 'identity_verified',
                'original_artifact_verified', 'logged_model_load_verified')
    require(len(outcomes) == 8 and len({r['task'] for r in outcomes}) == 8
            and len({r.get('run_id') for r in outcomes}) == 8
            and all(r['status'] == 'success' and r.get('run_id')
                    and all(r.get(flag) is True for flag in verified) for r in outcomes),
            'All eight remote fits must verify before recovery')
    # MLflow model reload may prepend its bundled code to sys.path. Use the
    # verified checkout's private configuration explicitly.
    schema = ORDERED_SCHEMA if ordered else SCHEMA
    engine = get_engine(replace(load_settings(Path.cwd()/'.env'), rds_db=schema),
                        timeout=10, read_profile='compressed')
    try:
        view_sha = ('43a04a65753495f1c44e26d3d7d3b859c084f3cbb43fd9511168420432aca7e6'
                    if ordered else '777aec7e20a6268364270dced7f212c9023d9fd2e2bdd402b3ec201c3586af1e')
        require(_check_practice_target(engine, schema) == view_sha, 'Unexpected practice view')
        status, message = batch_state(engine, BATCH)
        marker = f'verified saved execution {execution_id}; eight shared model receipts'
        done = f'post_load retrain_and_log: done ({marker})'
        require(status == 'loaded' and bool(message), 'Committed practice batch required')
        if message.splitlines()[-1] == done:
            return {'status': 'loaded', 'post_load': 'done', 'already_recorded': True}
        latest = message.splitlines()[-1]
        require(latest == f'post_load retrain_and_log: failed (execution_id={ORDERED_EXECUTION})'
                if ordered else latest.startswith('post_load retrain_and_log: pending'),
                'Expected original failed or pending batch state')
        _, version, _ = load_training_data(engine)
        require(version == DATASET and batch_state(engine, BATCH) == (status, message), 'Practice state changed')
        record_post_load(engine, BATCH, 'retrain_and_log', 'done', marker)
        final_status, final_message = batch_state(engine, BATCH)
        require(final_status == 'loaded' and final_message and final_message.splitlines()[-1] == done,
                'Recovery receipt missing')
        return {'status': 'loaded', 'post_load': 'done', 'already_recorded': False, 'dataset_version': version}
    finally:
        engine.dispose()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root', type=Path)
    parser.add_argument('--evidence', type=Path)
    parser.add_argument('--record-recovery', action='store_true')
    parser.add_argument('--ordered', action='store_true', help='Recover the original ordered rehearsal')
    parser.add_argument('--plan-only', action='store_true', help='Verify saved fits and keys without service access')
    args = parser.parse_args()
    os.environ.setdefault('MLFLOW_HTTP_REQUEST_TIMEOUT', '15')
    os.environ.setdefault('MLFLOW_HTTP_REQUEST_MAX_RETRIES', '0')
    os.environ.setdefault('MLFLOW_ARTIFACT_UPLOAD_DOWNLOAD_TIMEOUT', '30')
    try:
        evidence = args.evidence or Path('docs/evidence') / (
            'fresh_ordered_rehearsal.json' if args.ordered else 'cumulative_task_budget_training.json')
        planned = (plan_ordered if args.ordered else plan)(args.root, evidence)
        if args.plan_only:
            print(json.dumps({context['task_id']: key for _, context, key, _ in planned}, indent=2))
            return 0
        from mlflow import MlflowClient
        uri = os.environ.get('MLFLOW_TRACKING_URI', '').strip()
        target = urlsplit(uri)
        require(target.scheme in ('http', 'https') and target.hostname
                and not target.username and not target.password, 'Set the shared tracking URI')
        outcomes = publish(args.root, planned, MlflowClient(tracking_uri=uri))
        if any(item['status'] != 'success' for item in outcomes):
            return 1
        if args.record_recovery:
            result = record_recovery(outcomes, args.root.name, ordered=args.ordered)
            _save(args.root/'batch_recovery.json', result)
            print(json.dumps(result))
        return 0
    except (ValueError, KeyError, OSError, TrackingError) as error:
        message = str(error) if not isinstance(error, OSError) else type(error).__name__
        parser.exit(1, f'Saved recovery stopped: {type(error).__name__}: {message}\n')


if __name__ == '__main__':
    raise SystemExit(main())

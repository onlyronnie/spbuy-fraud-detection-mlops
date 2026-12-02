"""Explicit live synthetic MLflow adapter check; no analytics RDS writes or graded model runs."""

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import uuid

import joblib

from scripts.demo_training_contract import example_request
from src.ml.features import FEATURE_COLUMNS, build_features
from src.ml.runner import load_manifest, run_manifest
from src.ml.tracking import log_model


def verify(tracking_uri, manifest_path, output_dir):
    output_dir.mkdir(parents=True, exist_ok=False)
    os.environ['MLFLOW_TRACKING_URI'] = tracking_uri
    execution = 'tracking-check-' + datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ') + '-' + uuid.uuid4().hex[:8]
    request = example_request(output_dir / 'unused-template')
    report = run_manifest(load_manifest(manifest_path), request, output_dir / 'training')
    if [t['result']['status'] for t in report['tasks']] != ['success', 'failure', 'success']:
        raise ValueError('Expected explicit success/failure/success synthetic tasks')
    receipts = []
    calls = []
    for task in report['tasks']:
        result = task['result']
        if result['status'] != 'success':
            continue
        pipeline = joblib.load(result['artifact']['path'])
        result['parameters'] = {'algorithm': type(pipeline['model']).__name__,
            'settings': pipeline['model'].get_params(deep=False), 'seed': request.seed,
            'features': list(FEATURE_COLUMNS)}
        context = {'batch_id': 'synthetic-only', 'execution_id': execution,
                   'task_id': task['task_id'], 'seconds': task['seconds'],
                   'protocol_version': 'synthetic-infrastructure-v1',
                   'reference_sha256': 'a' * 64, 'selection_reference': 'synthetic-selection'}
        calls.append((result, context))
        receipts.append(log_model(result, context))
    retry = log_model(*calls[0])
    if not retry['reused_existing_run'] or retry['run_id'] != receipts[0]['run_id']:
        raise ValueError('Serial retry created a duplicate instead of reusing the verified run')
    import mlflow
    client = mlflow.tracking.MlflowClient()
    runs = client.search_runs([receipts[0]['experiment_id']],
                               filter_string=f"tags.etl_run_id = '{execution}'")
    if len(runs) != 2 or {r.info.run_id for r in runs} != {r['run_id'] for r in receipts}:
        raise ValueError('Execution filter did not return exactly its two successful task runs')
    if any(r.data.tags.get('purpose') != 'infrastructure-test' for r in runs):
        raise ValueError('Synthetic run was not clearly labelled')
    features = build_features(request.selection)
    expected = joblib.load(calls[0][0]['artifact']['path']).predict(features).tolist()
    child = os.environ.copy()
    for key in list(child):
        if key.startswith('AWS_') or key in ('PYTHONPATH','MLFLOW_TRACKING_USERNAME',
                                           'MLFLOW_TRACKING_PASSWORD','MLFLOW_TRACKING_TOKEN'):
            child.pop(key, None)
    child['MLFLOW_DISABLE_AGENT_HINT'] = '1'
    program = ('import json,sys,pandas as pd,mlflow; '
               'mlflow.set_tracking_uri(sys.argv[1]); '
               'model=mlflow.sklearn.load_model(sys.argv[2]); '
               'print(json.dumps(model.predict(pd.DataFrame(json.load(sys.stdin))).tolist()))')
    clean_predictions = []
    with tempfile.TemporaryDirectory() as directory:
        for receipt in receipts:
            completed = subprocess.run([sys.executable,'-I','-c',program,tracking_uri,receipt['model_uri']],
                input=json.dumps(features.to_dict(orient='list')), cwd=directory, env=child,
                capture_output=True,text=True,timeout=90,check=True)
            predictions = json.loads(completed.stdout)
            if predictions != expected:
                raise ValueError('Clean-process synthetic predictions do not match')
            clean_predictions.append(predictions)
    evidence = {'observed_at_utc': datetime.now(timezone.utc).isoformat(),
        'scope': 'explicit synthetic infrastructure test; not graded model execution or ETL rehearsal',
        'tracking_uri': tracking_uri, 'client_version': mlflow.__version__,
        'execution_id': execution, 'training_demo_status': report['status'],
        'forced_failure_retained': True, 'successful_tasks_logged': 2,
        'execution_filter_verified': True, 'serial_retry_same_run_id': retry['run_id'],
        'no_duplicate_on_serial_retry': True, 'clean_process_predictions': clean_predictions,
        'aws_credentials_used': False, 'analytics_rds_writes_performed': False,
        'registry_changes': False, 'receipts': receipts}
    (output_dir/'verification.json').write_text(json.dumps(evidence,indent=2),encoding='utf-8')
    return evidence


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--tracking-uri',required=True)
    parser.add_argument('--manifest',type=Path,default=Path('config/model_tasks_demo.yaml'))
    parser.add_argument('--output-dir',type=Path,required=True)
    args = parser.parse_args()
    print(json.dumps(verify(args.tracking_uri,args.manifest,args.output_dir),indent=2))


if __name__=='__main__':
    main()

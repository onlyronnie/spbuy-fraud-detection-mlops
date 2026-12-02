"""Log an already fitted Shajesh V1; never register/promote a champion."""

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
from urllib.parse import urlparse

import joblib
import numpy as np
import pandas as pd

from src.ml.training_contract import validate_result


def validated_result(result_path):
    result = json.loads(result_path.read_text(encoding='utf-8'))
    validate_result(result)
    if (result['status'] != 'success' or result['demonstration'] or result['student_id'] != 'shajesh'
            or result['model_version'] != 'shajesh-tree-v1'):
        raise ValueError('A successful non-demo Shajesh result is required')
    artifact = result_path.parent / 'pipeline.joblib'
    digest = hashlib.sha256(artifact.read_bytes()).hexdigest()
    if digest != result['artifact']['sha256']:
        raise ValueError('Fitted artifact hash mismatch; logging stopped')
    return result, artifact


def log_saved_result(result_path, tracking_uri, experiment, source_commit):
    if len(source_commit) != 40 or any(c not in '0123456789abcdef' for c in source_commit):
        raise ValueError('Exact source commit SHA required')
    parsed = urlparse(tracking_uri)
    if parsed.scheme not in ('http', 'https') or not parsed.netloc or parsed.username or parsed.password:
        raise ValueError('HTTP(S) tracking URI without embedded credentials required')
    result, artifact = validated_result(result_path)
    receipt_path = result_path.parent / 'mlflow_run.json'
    if receipt_path.exists():
        raise ValueError('MLflow receipt already exists; reuse the recorded run rather than duplicate it')
    import mlflow
    from mlflow.models import infer_signature
    if mlflow.__version__ != '3.18.0':
        raise ValueError('This server requires the tested mlflow==3.18.0 client')
    os.environ.setdefault('MLFLOW_SUPPRESS_PRINTING_URL_TO_STDOUT', 'true')
    os.environ.setdefault('MLFLOW_HTTP_REQUEST_TIMEOUT', '20')
    os.environ.setdefault('MLFLOW_HTTP_REQUEST_MAX_RETRIES', '0')
    os.environ.setdefault('MLFLOW_ARTIFACT_UPLOAD_DOWNLOAD_TIMEOUT', '30')
    mlflow.set_tracking_uri(tracking_uri)
    exp = mlflow.set_experiment(experiment)
    model = joblib.load(artifact)  # only the locally produced, hash-verified artifact
    # Synthetic probes contain no real customer/order values or labels.
    probe = pd.DataFrame({'log_order_value':[0.,float(np.log1p(10)),float(np.log1p(100))],
                          'order_value_per_item':[0.,5.,100.], 'payment_method':['cash']*3,
                          'collect_type':['delivery']*3,'country_code':['MY']*3})
    expected = model.predict(probe)
    with mlflow.start_run(run_name='shajesh-tree-v1-base-' + datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')) as run:
        mlflow.set_tags({'student_id':'shajesh','model_version':result['model_version'],'purpose':'graded-v1',
                         'pbi':'PBI-19/PBI-20','dataset_version':result['dataset_version'],
                         'protocol_version':result['parameters']['protocol_version'],
                         'reference_sha256':result['parameters']['reference_sha256'],
                         'fitted_artifact_sha256':result['artifact']['sha256'],
                         'source_commit':source_commit,
                         'reference_dataset_version':result['parameters']['reference_dataset_version'],
                         'promotion_allowed':'false',
                         'promotion_reason':'pending_team_review',
                         'selection_meets_recall_floor':str(result['selection_meets_recall_floor']).lower()})
        params = {key: json.dumps(value) if isinstance(value,(list,dict)) else value
                  for key,value in result['parameters'].items() if value is not None}
        mlflow.log_params(params)
        mlflow.log_metrics(result['metrics'])
        mlflow.log_metric('training_seconds', result['seconds'])
        mlflow.log_artifact(str(artifact), artifact_path='fitted')
        mlflow.log_dict({key:result[key] for key in ('parameters','metrics','training_oof_metrics',
            'folds','training_rows','selection_rows','selection_meets_recall_floor')}, 'evaluation.json')
        info = mlflow.sklearn.log_model(model, name='model', serialization_format='cloudpickle',
            code_paths=['src'], signature=infer_signature(probe, expected),
            pip_requirements=['mlflow==3.18.0','scikit-learn==1.9.1','pandas==3.1.1',
                              'numpy==2.5.5','joblib==1.6.0','cloudpickle==3.1.3'])
        model_uri = info.model_uri
        loaded = mlflow.sklearn.load_model(model_uri)
        if not np.array_equal(loaded.predict(probe), expected):
            raise ValueError('Reloaded model predictions differ')
        if not np.allclose(loaded.predict_proba(probe), model.predict_proba(probe)):
            raise ValueError('Reloaded model probabilities differ')
        run_id = run.info.run_id
    verified = mlflow.tracking.MlflowClient().get_run(run_id)
    if verified.info.status != 'FINISHED' or verified.data.metrics != {**result['metrics'],'training_seconds':result['seconds']}:
        raise ValueError('Run status or logged metrics do not match the fitted result')
    receipt = {'tracking_uri':tracking_uri,'experiment_id':exp.experiment_id,
               'experiment_name':experiment,'run_id':run_id,'model_uri':model_uri,
               'status':verified.info.status,'artifact_sha256':result['artifact']['sha256'],
               'source_commit':source_commit,
               'reload_predictions':expected.tolist(),
               'reload_probabilities':model.predict_proba(probe).tolist(),
               'reload_probabilities_verified':True,
               'registered_model':None,'champion_promoted':False,
               'run_url':tracking_uri.rstrip('/')+f'/#/experiments/{exp.experiment_id}/runs/{run_id}'}
    receipt_path.write_text(json.dumps(receipt,indent=2),encoding='utf-8')
    return receipt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--result',type=Path,required=True)
    parser.add_argument('--experiment',required=True)
    parser.add_argument('--source-commit',required=True)
    parser.add_argument('--tracking-uri',default=os.environ.get('MLFLOW_TRACKING_URI'))
    args = parser.parse_args()
    if not args.tracking_uri:
        parser.error('Set MLFLOW_TRACKING_URI or pass --tracking-uri')
    print(json.dumps(log_saved_result(args.result,args.tracking_uri,args.experiment,args.source_commit),indent=2))


if __name__ == '__main__':
    main()

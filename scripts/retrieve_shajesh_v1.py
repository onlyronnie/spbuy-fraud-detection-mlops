"""Read and verify Shajesh's published V1 run; creates no MLflow runs or registry entries."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import tempfile

import numpy as np
import pandas as pd


def retrieve(evidence_path, tracking_uri):
    import mlflow
    if mlflow.__version__ != '3.18.0':
        raise ValueError('Use mlflow==3.18.0 for the shared server')
    evidence = json.loads(evidence_path.read_text(encoding='utf-8'))
    receipt = evidence['mlflow']
    os.environ.setdefault('MLFLOW_HTTP_REQUEST_TIMEOUT', '20')
    os.environ.setdefault('MLFLOW_HTTP_REQUEST_MAX_RETRIES', '0')
    os.environ.setdefault('MLFLOW_ARTIFACT_UPLOAD_DOWNLOAD_TIMEOUT', '30')
    mlflow.set_tracking_uri(tracking_uri)
    client = mlflow.tracking.MlflowClient()
    run = client.get_run(receipt['run_id'])
    if run.info.run_id != receipt['run_id'] or run.info.status != 'FINISHED':
        raise ValueError('Original finished run not found')
    for name, expected in evidence['metrics'].items():
        if run.data.metrics.get(name) != expected:
            raise ValueError(f'Original run metric mismatch: {name}')
    for name, expected in [('student_id', 'shajesh'), ('model_version', evidence['model_version']),
                           ('dataset_version', evidence['dataset_version']),
                           ('source_commit', receipt['source_commit']),
                           ('fitted_artifact_sha256', evidence['artifact_sha256'])]:
        if run.data.tags.get(name) != expected:
            raise ValueError(f'Original run identity mismatch: {name}')
    # Download the original fitted file to establish byte identity. Do not unpickle it here.
    with tempfile.TemporaryDirectory() as folder:
        original = client.download_artifacts(run.info.run_id, 'fitted/pipeline.joblib', folder)
        digest = hashlib.sha256(Path(original).read_bytes()).hexdigest()
        if digest != evidence['artifact_sha256']:
            raise ValueError('Original fitted model hash mismatch')
    # Load only this project-produced model from the published run/model identity.
    # Serialized ML models execute Python; reviewers should first review/trust their source.
    model_id = receipt['model_uri'].removeprefix('models:/')
    if client.get_logged_model(model_id).source_run_id != run.info.run_id:
        raise ValueError('Logged model does not belong to the original run')
    loaded = mlflow.sklearn.load_model(receipt['model_uri'])
    probe = pd.DataFrame({'log_order_value': [0., float(np.log1p(10)), float(np.log1p(100))],
                          'order_value_per_item': [0., 5., 100.], 'payment_method': ['cash'] * 3,
                          'collect_type': ['delivery'] * 3, 'country_code': ['MY'] * 3})
    predictions = loaded.predict(probe).tolist()
    if predictions != receipt['reload_predictions']:
        raise ValueError('Retrieved predictions differ from the published synthetic probe')
    if 'reload_probabilities' in receipt and not np.allclose(
            loaded.predict_proba(probe), receipt['reload_probabilities'], rtol=0, atol=1e-12):
        raise ValueError('Retrieved probabilities differ from the published synthetic probe')
    return {'run_id': run.info.run_id, 'model_uri': receipt['model_uri'],
            'status': run.info.status, 'metrics_match': True, 'identity_matches': True,
            'original_fitted_artifact_sha256': digest, 'synthetic_predictions': predictions,
            'verification': 'passed; reviewer must record their own identity and execution date'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--evidence', type=Path, default=Path('docs/evidence/shajesh_v1.json'))
    parser.add_argument('--tracking-uri', default=os.environ.get('MLFLOW_TRACKING_URI'))
    args = parser.parse_args()
    if not args.tracking_uri:
        parser.error('Set MLFLOW_TRACKING_URI or pass --tracking-uri')
    print(json.dumps(retrieve(args.evidence, args.tracking_uri), indent=2))


if __name__ == '__main__':
    main()

"""Shared PBI-35 adapter: log verified fitted tasks, never register/promote a model.

Review owner: Titus. ETL calls log_model(result, context) after training. Explicit
demonstrations go to their own experiment and cannot masquerade as graded ETL.
"""

import hashlib
from contextlib import contextmanager
import json
import math
import os
from pathlib import Path
import shutil
import tempfile
from time import perf_counter, time_ns
from urllib.parse import urlsplit

import joblib

from src.ml.training_contract import validate_result


class TrackingError(RuntimeError):
    """Stable, non-secret failure codes; raw service exceptions stay out of reports."""


# The fitted wrappers reference Python modules by name when MLflow reloads them.
# Keep the import closure for the reviewed V1/V2 roster. Other models keep the
# full source bundle so an unfamiliar estimator does not lose its dependencies.
_MODEL_SOURCES = {
    'src.ml.models.elan_v1.ElanV1Model': (
        ('elan-hgb-v1', 'elan-hgb-v2'), ('ml/models/elan_v1.py',)),
    'src.ml.models.shajesh_v1.ThresholdModel': (
        ('shajesh-tree-v1', 'shajesh-forest-v2'), ('ml/models/shajesh_v1.py',)),
    'src.ml.models.titus_model.ThresholdedModel': (
        ('titus-mlp-v1', 'titus-mlp-ensemble-v2'), ('ml/models/titus_model.py',)),
    'src.ml.models.veron_v1.ThresholdedModel': (
        ('veron-v1-logreg', 'veron-v2-logreg-crosses'),
        ('ml/models/veron_v1.py', 'ml/models/veron_v2.py',
         'data/clean.py', 'data/join.py', 'data/quality.py')),
}


def _model_source_paths(result, context, model):
    model_type = type(model)
    entry = _MODEL_SOURCES.get(f'{model_type.__module__}.{model_type.__name__}')
    if entry is None or result['model_version'] not in entry[0] or context.get('purpose'):
        return None
    return ('ml/models/__init__.py', 'ml/features.py', 'ml/training_contract.py', *entry[1])


def _confirmed_lookup_outage(error, uri):
    # MLflow can emit a plain exception with no underlying Requests error.
    # During lookup, use a separate health response to confirm availability.
    import requests

    if isinstance(error, (TrackingError, ValueError)) or getattr(error, 'error_code', None) in (
            'UNAUTHENTICATED', 'PERMISSION_DENIED', 'INVALID_PARAMETER_VALUE',
            'BAD_REQUEST', 'RESOURCE_DOES_NOT_EXIST', 'RESOURCE_ALREADY_EXISTS',
            'INVALID_STATE', 'ENDPOINT_NOT_FOUND'):
        return False
    if isinstance(error, requests.HTTPError) and error.response is not None:
        if error.response.status_code not in (502, 503, 504):
            return False
    try:
        with requests.get(uri.rstrip('/') + '/health', timeout=3, allow_redirects=False) as response:
            return response.status_code in (502, 503, 504)
    except (requests.ConnectionError, requests.Timeout):
        return True
    except requests.RequestException:
        return False


def _inputs(result, context):
    validate_result(result)
    if result['status'] != 'success':
        raise TrackingError('SUCCESSFUL_FIT_REQUIRED')
    required = ('batch_id', 'execution_id', 'task_id', 'protocol_version',
                'reference_sha256', 'selection_reference')
    if any(not isinstance(context.get(k), str) or not context[k].strip() for k in required):
        raise TrackingError('VERSIONED_ETL_CONTEXT_REQUIRED')
    seconds = context.get('seconds')
    if isinstance(seconds, bool) or not isinstance(seconds, (int, float)) or not math.isfinite(seconds) or seconds < 0:
        raise TrackingError('MEASURED_TRAINING_SECONDS_REQUIRED')
    if not result['demonstration'] and (context['selection_reference'] != 'base_selection_val_v1'
            or len(context['reference_sha256']) != 64
            or any(c not in '0123456789abcdef' for c in context['reference_sha256'])):
        raise TrackingError('APPROVED_REFERENCE_IDENTITY_REQUIRED')
    reference_version = context.get('reference_dataset_version')
    if not result['demonstration'] and (not isinstance(reference_version, str)
            or len(reference_version) != 64 or any(c not in '0123456789abcdef' for c in reference_version)):
        raise TrackingError('REFERENCE_DATASET_VERSION_REQUIRED')
    path = Path(result['artifact']['path'])
    with path.open('rb') as handle:
        if hashlib.file_digest(handle, 'sha256').hexdigest() != result['artifact']['sha256']:
            raise TrackingError('FITTED_ARTIFACT_HASH_MISMATCH')
    model = joblib.load(path)  # caller/runner accepts only reviewed repository-produced artifacts
    if not callable(getattr(model, 'predict', None)):
        raise TrackingError('RELOADABLE_PREDICTOR_REQUIRED')
    parameters = result.get('parameters') or getattr(model, 'metadata', None)
    if not parameters and result['student_id'] == 'titus' and result['model_version'] in {
            'titus-mlp-v1', 'titus-mlp-ensemble-v2'}:
        metadata = json.loads(path.with_name(f'{path.stem}_metadata.json').read_text(encoding='utf-8'))
        expected = {key: result[key] for key in ('student_id', 'model_version', 'dataset_version',
                                                'contract_version', 'threshold')}
        expected.update(selection_metrics=result['metrics'], reference_sha256=context['reference_sha256'],
                        selection_reference=context['selection_reference'])
        if (not all(metadata.get(key) == value for key, value in expected.items())
                or getattr(model, 'threshold', None) != expected['threshold']
                or not isinstance(metadata.get('settings'), dict) or not metadata['settings']):
            raise TrackingError('MODEL_SETTINGS_RECEIPT_MISMATCH')
        parameters = {key: metadata[key] for key in ('algorithm', 'settings', 'features', 'threshold',
                      'threshold_rule', 'seed', 'cv_folds', 'minimum_recall')}
    details = result.get('details')
    if not parameters and isinstance(details, dict) and isinstance(details.get('settings'), dict):
        parameters = {k: details[k] for k in ('model', 'settings', 'seed', 'features',
                      'threshold', 'threshold_rule', 'protocol_version', 'reference_sha256') if k in details}
        if not details['settings']:
            parameters = None
    if not isinstance(parameters, dict) or not parameters:
        raise TrackingError('MODEL_SETTINGS_REQUIRED')
    encoded = json.dumps(parameters, sort_keys=True, allow_nan=False, separators=(',', ':'))
    identity = {k: result[k] for k in ('student_id', 'model_version', 'dataset_version', 'demonstration')}
    identity.update({k: context[k] for k in required})
    source_commit = context.get('source_commit')
    if source_commit is not None:
        if (not isinstance(source_commit, str) or len(source_commit) != 40
                or any(c not in '0123456789abcdef' for c in source_commit)):
            raise TrackingError('INVALID_SOURCE_REVISION')
        identity['source_commit'] = source_commit
    purpose = context.get('purpose')
    if purpose is not None:
        if purpose != 'graded-v2' or result['demonstration'] or source_commit is None:
            raise TrackingError('INVALID_TRACKING_PURPOSE')
        identity['purpose'] = purpose
    if reference_version is not None:
        identity['reference_dataset_version'] = reference_version
    gate = context.get('promotion_gate')
    if gate is not None:
        if not isinstance(gate, dict) or type(gate.get('promotion_allowed')) is not bool:
            raise TrackingError('INVALID_PROMOTION_GATE')
        identity['promotion_allowed'] = gate['promotion_allowed']
        identity['promotion_gate_json'] = json.dumps(gate, sort_keys=True, allow_nan=False)
    elif not result['demonstration']:
        identity['promotion_allowed'] = False
        identity['promotion_gate_json'] = '{"triggers":["PROMOTION_HISTORY_UNVERIFIED"]}'
    source_paths = _model_source_paths(result, context, model)
    identity.update(artifact_sha256=result['artifact']['sha256'],
                    metadata_sha256=hashlib.sha256(encoded.encode()).hexdigest(),
                    bundled_source_sha256=_source_digest(_source_files(source_paths)))
    key = hashlib.sha256(json.dumps(identity, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    return path, model, parameters, identity, key


def _source_files(relative_paths=None):
    source = Path(__file__).resolve().parents[2] / 'src'
    paths = source.rglob('*.py') if relative_paths is None else (source / name for name in relative_paths)
    files = []
    for path in sorted(paths):
        if not path.resolve().is_relative_to(source):
            raise TrackingError('SOURCE_OUTSIDE_PROJECT')
        files.append((path.relative_to(source), path.read_bytes()))
    return files


def _source_digest(files):
    digest = hashlib.sha256()
    for relative, data in files:
        digest.update(relative.as_posix().encode() + b'\0' + data + b'\0')
    return digest.hexdigest()


def _stage_sources(folder, expected_digest, relative_paths=None):
    """Bundle Python source, excluding caches, secrets, data and arbitrary symlinks."""
    files = _source_files(relative_paths)
    if _source_digest(files) != expected_digest:
        raise TrackingError('SOURCE_CHANGED_DURING_LOGGING')
    for relative, data in files:
        target = folder / 'src' / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    return str(folder / 'src')


def _verify(client, mlflow, run_id, result, context, identity, key, *, phases=None, verify_original=None):
    if phases is None:
        phases = {}
    started = perf_counter()
    run = client.get_run(run_id)
    if run.info.status != 'FINISHED':
        raise TrackingError('LOGGED_RUN_NOT_FINISHED')
    for name, value in identity.items():
        expected = str(value).lower() if isinstance(value, bool) else str(value)
        if run.data.tags.get(name) != expected:
            raise TrackingError('RUN_IDENTITY_MISMATCH')
    if run.data.tags.get('etl_log_key') != key:
        raise TrackingError('LOGGING_IDENTITY_MISMATCH')
    metrics = {f'selection_{k}': v for k, v in result['metrics'].items()}
    metrics['training_seconds'] = context['seconds']
    if any(run.data.metrics.get(k) != value for k, value in metrics.items()):
        raise TrackingError('LOGGED_METRIC_MISMATCH')
    phases['run_readback'] = perf_counter() - started
    started = perf_counter()
    with tempfile.TemporaryDirectory() as folder:
        downloaded = client.download_artifacts(run_id, 'fitted/model.joblib', folder)
        phases['original_download'] = perf_counter() - started
        started = perf_counter()
        with Path(downloaded).open('rb') as handle:
            if hashlib.file_digest(handle, 'sha256').hexdigest() != result['artifact']['sha256']:
                raise TrackingError('DOWNLOADED_ARTIFACT_HASH_MISMATCH')
        phases['original_hash'] = perf_counter() - started
        if verify_original is not None:
            started = perf_counter()
            verify_original(Path(downloaded))
            phases['original_fresh_process_reload'] = perf_counter() - started
    started = perf_counter()
    models = client.search_logged_models(experiment_ids=[run.info.experiment_id],
                                         filter_string=f"source_run_id = '{run_id}'")
    if len(models) != 1 or models[0].source_run_id != run_id:
        raise TrackingError('EXACT_LOGGED_MODEL_REQUIRED')
    model_uri = f'models:/{models[0].model_id}'
    phases['linked_model_lookup'] = perf_counter() - started
    started = perf_counter()
    loaded = mlflow.sklearn.load_model(model_uri)
    phases['linked_model_download_and_load'] = perf_counter() - started
    if not callable(getattr(loaded, 'predict', None)):
        raise TrackingError('LOGGED_MODEL_NOT_LOADABLE')
    return {'status': 'success', 'run_id': run_id, 'model_uri': model_uri,
            'logging_identity': key,
            'experiment_id': run.info.experiment_id, 'phase_seconds': phases,
            'artifact_sha256': result['artifact']['sha256'],
            'metrics_verified': True, 'identity_verified': True,
            'original_artifact_verified': True, 'logged_model_load_verified': True,
            'registered_model': None, 'champion_promoted': False}


@contextmanager
def _quiet_run_links():
    """SDK emoji URL output can break Windows encodings and machine-readable stdout."""
    name = 'MLFLOW_SUPPRESS_PRINTING_URL_TO_STDOUT'
    previous = os.environ.get(name)
    os.environ[name] = 'true'
    try:
        yield
    finally:
        if previous is None:
            os.environ.pop(name, None)
        else:
            os.environ[name] = previous


def _log_sklearn_model(mlflow, model, source_path, phases):
    from mlflow.models import Model

    class TimedSklearnFlavor:
        # Model.log uses the flavor name in server metadata.
        __name__ = mlflow.sklearn.__name__

        @staticmethod
        def save_model(**kwargs):
            started = perf_counter()
            try:
                return mlflow.sklearn.save_model(**kwargs)
            finally:
                phases['sdk_local_model_save'] = perf_counter() - started

    started = perf_counter()
    try:
        return Model.log(artifact_path=None, name='model', flavor=TimedSklearnFlavor(), sk_model=model,
                         serialization_format='cloudpickle', code_paths=[source_path],
                         pip_requirements=['mlflow==3.18.0', 'scikit-learn==1.9.1',
                                           'pandas==3.1.1', 'numpy==2.5.5',
                                           'joblib==1.6.0', 'cloudpickle==3.1.3'])
    finally:
        phases['sdk_model_log_outside_local_save'] = max(
            0.0, perf_counter() - started - phases.get('sdk_local_model_save', 0.0))


@_quiet_run_links()
def log_model(result, context, *, verify_original=None):
    """Log one trusted fitted result; serial retry reuses a fully verified finished run.

    Failed attempts remain visible. Tag lookup is not a distributed unique-key
    transaction: concurrent duplicate finished runs fail verification explicitly.
    No raw training/selection rows or prediction examples are uploaded.
    """
    phases = {}
    invocation_start = perf_counter()
    lookup_in_progress = False
    key = None
    try:
        started = invocation_start
        path, model, parameters, identity, key = _inputs(result, context)
        phases['local_fitted_validation'] = perf_counter() - started
        started = perf_counter()
        uri = (os.getenv('MLFLOW_TRACKING_URI') or '').strip()
        parsed = urlsplit(uri)
        if parsed.scheme not in ('http', 'https') or not parsed.hostname or parsed.username or parsed.password:
            raise TrackingError('HTTP_TRACKING_CONFIGURATION_REQUIRED')
        import mlflow
        if mlflow.__version__ != '3.18.0':
            raise TrackingError('MATCHING_MLFLOW_3_18_CLIENT_REQUIRED')
        os.environ.setdefault('MLFLOW_HTTP_REQUEST_TIMEOUT', '20')
        os.environ.setdefault('MLFLOW_HTTP_REQUEST_MAX_RETRIES', '0')
        os.environ.setdefault('MLFLOW_ARTIFACT_UPLOAD_DOWNLOAD_TIMEOUT', '30')
        mlflow.set_tracking_uri(uri)
        client = mlflow.tracking.MlflowClient()
        name = 'spbuy-etl-integration-tests' if result['demonstration'] else 'spbuy-etl-models'
        lookup_in_progress = True
        experiment = mlflow.set_experiment(name)
        existing = client.search_runs([experiment.experiment_id],
                                       filter_string=f"tags.etl_log_key = '{key}'", run_view_type=3)
        lookup_in_progress = False
        phases['tracking_setup_and_retry_lookup'] = perf_counter() - started
        finished = [run for run in existing if run.info.status == 'FINISHED']
        if any(getattr(run.info, 'lifecycle_stage', 'active') != 'active' for run in existing):
            raise TrackingError('LOGGING_HISTORY_REQUIRES_RECONCILIATION')
        if len(finished) > 1:
            raise TrackingError('DUPLICATE_FINISHED_LOGGING_IDENTITY')
        if len(existing) > 1 or (existing and not finished and existing[0].info.status != 'RUNNING'):
            raise TrackingError('LOGGING_HISTORY_REQUIRES_RECONCILIATION')
        if finished:
            receipt = _verify(client, mlflow, finished[0].info.run_id, result, context, identity, key,
                              phases=phases, verify_original=verify_original)
            receipt['phase_seconds'] = phases
            receipt['reused_existing_run'] = True
            return receipt
        if any(run.info.status == 'RUNNING' for run in existing):
            raise TrackingError('LOGGING_ALREADY_IN_PROGRESS')
        tags = {k: str(v).lower() if isinstance(v, bool) else str(v) for k, v in identity.items()}
        tags.update(etl_log_key=key, etl_run_id=context['execution_id'])
        tags.setdefault('purpose', 'infrastructure-test' if result['demonstration'] else 'etl-training')
        run_name = f"batch-{context['batch_id']}_{context['execution_id']}_{result['model_version']}" if context.get('purpose') else (
            f"batch-{context['batch_id']}_etl-{context['execution_id']}_{result['student_id']}_{result['model_version']}")
        started = perf_counter()
        with mlflow.start_run(run_name=run_name, experiment_id=experiment.experiment_id, tags=tags,
                              nested=mlflow.active_run() is not None) as run:
            phases['run_creation'] = perf_counter() - started
            started = perf_counter()
            # A direct-S3 client path would require AWS credentials. This service
            # must proxy artifacts; never silently depend on a developer's keys.
            if run.info.artifact_uri.startswith('s3:'):
                raise TrackingError('SERVER_ARTIFACT_PROXY_REQUIRED')
            from mlflow.entities import Metric, Param
            params = [Param(k, json.dumps(v, sort_keys=True, allow_nan=False)
                            if isinstance(v, (dict, list)) else str(v))
                      for k, v in parameters.items() if v is not None]
            timestamp = time_ns() // 1_000_000
            values = {f'selection_{k}': v for k, v in result['metrics'].items()}
            values['training_seconds'] = context['seconds']
            client.log_batch(run.info.run_id, params=params,
                             metrics=[Metric(k, v, timestamp, 0) for k, v in values.items()],
                             synchronous=True)
            phases['run_parameters_and_metrics'] = perf_counter() - started
            # Keep a consistent remote filename even when student artifacts differ.
            with tempfile.TemporaryDirectory() as folder:
                folder = Path(folder)
                original = folder / 'model.joblib'
                started = perf_counter()
                shutil.copyfile(path, original)
                phases['local_original_copy'] = perf_counter() - started
                started = perf_counter()
                mlflow.log_artifact(str(original), artifact_path='fitted')
                mlflow.log_dict({'identity': identity, 'parameters': parameters,
                                  'metrics': result['metrics']}, 'evaluation.json')
                phases['original_and_evaluation_upload'] = perf_counter() - started
                started = perf_counter()
                source_path = _stage_sources(folder / 'code', identity['bundled_source_sha256'],
                                             _model_source_paths(result, context, model))
                phases['local_source_staging'] = perf_counter() - started
                _log_sklearn_model(mlflow, model, source_path, phases)
            run_id = run.info.run_id
            started = perf_counter()
        phases['run_finalization'] = perf_counter() - started
        receipt = _verify(client, mlflow, run_id, result, context, identity, key, phases=phases, verify_original=verify_original)
        receipt['phase_seconds'] = phases
        receipt['reused_existing_run'] = False
        return receipt
    except Exception as original:
        outage = (lookup_in_progress and not isinstance(original, TrackingError)
                  and _confirmed_lookup_outage(original, uri))
        phases['unattributed_failure_seconds'] = max(
            0.0, perf_counter() - invocation_start - sum(phases.values()))
        error = original if isinstance(original, TrackingError) else TrackingError('MODEL_LOGGING_OR_READBACK_FAILED')
        if outage:
            error = TrackingError('TRACKING_TRANSPORT_UNAVAILABLE')
        error.logging_identity = key
        error.phase_seconds = phases
        raise error from None

"""One-command ETL orchestration; separate preparation, committed data and model/log outcomes.

Live integration awaits shared review and a complete model roster. Promotion
separately requires actual selection history. A --prepare-only run never writes analytics RDS or claims full ETL success.
"""

import argparse
from concurrent.futures import ProcessPoolExecutor, FIRST_COMPLETED, wait
from dataclasses import dataclass
import hashlib
import importlib
import json
import math
import multiprocessing
import os
from pathlib import Path
import re
import time
from types import SimpleNamespace
from urllib.parse import urlsplit, urlunsplit

from src.etl.cli import new_execution_id
from src.etl.retrain import retrain_after_load

STAGES = ('download', 'validate', 'clean', 'join', 'load', 'cumulative', 'training', 'logging')
LOGGING_PHASES = (
    'local_fitted_validation', 'tracking_setup_and_retry_lookup', 'run_creation',
    'run_parameters_and_metrics', 'local_original_copy', 'original_and_evaluation_upload',
    'local_source_staging', 'sdk_local_model_save', 'sdk_model_log_outside_local_save', 'run_finalization',
    'run_readback', 'original_download', 'original_hash', 'linked_model_lookup',
    'linked_model_download_and_load', 'original_fresh_process_reload', 'unattributed_failure_seconds',
)


@dataclass
class Services:
    download: object
    validate: object
    clean: object
    join: object
    load: object = None
    cumulative: object = None
    prepare_request: object = None
    train: object = None
    log_model: object = None
    record_post_load: object = None
    close: object = None
    publisher_workers: int = 0
    resource_preflight: object = None


def _save(path, value):
    temporary = path.with_suffix('.json.tmp')
    temporary.write_text(json.dumps(value, indent=2, allow_nan=False), encoding='utf-8')
    temporary.replace(path)


def _source(url):
    parsed = urlsplit(url)
    if parsed.scheme not in ('http', 'https') or not parsed.hostname or parsed.username is not None or parsed.password is not None:
        raise ValueError('Public HTTP(S) inputs without embedded credentials required')
    # Query strings can contain signed tokens: retain a hash, not their values.
    return {'url': urlunsplit((parsed.scheme, parsed.netloc, parsed.path, '', '')),
            'url_sha256': hashlib.sha256(url.encode()).hexdigest(),
            'query_omitted': bool(parsed.query)}


def run_pipeline(urls, batch_id, execution_id, output_root, services, manifest=None, prepare_only=False):
    if not re.fullmatch(r'[A-Za-z0-9_-]{1,64}', batch_id):
        raise ValueError('Safe batch identity required')
    if not re.fullmatch(r'[A-Za-z0-9_-]{1,96}', execution_id):
        raise ValueError('Safe execution identity required')
    if set(urls) != {'customers', 'orders', 'labels'}:
        raise ValueError('Exactly three named source URLs required')
    sources = {name: _source(url) for name, url in urls.items()}
    if not prepare_only:
        callbacks = ('load', 'cumulative', 'prepare_request', 'train', 'log_model', 'record_post_load')
        if not manifest or not manifest.get('tasks') or any(not callable(getattr(services, k)) for k in callbacks):
            raise ValueError('Complete real adapters/manifest required before any full-run side effect')
        if services.resource_preflight is not None:
            services.resource_preflight()
    folder = Path(output_root) / execution_id
    folder.mkdir(parents=True, exist_ok=False)
    started = time.perf_counter()
    report = {'batch_id': batch_id, 'execution_id': execution_id, 'sources': sources,
              'mode': 'prepare_only' if prepare_only else 'full', 'status': 'running',
              'data_committed': False, 'stages': [], 'models': []}
    states = {}
    fatal = False
    values = {}

    def persist():
        report['seconds'] = round(time.perf_counter() - started, 6)
        _save(folder / 'summary.json', report)

    def stage(name, operation, summary, fatal_on_error=True):
        nonlocal fatal
        tick = time.perf_counter()
        try:
            value = operation()
            detail = summary(value)
            json.dumps(detail, allow_nan=False)
            record = {'stage': name, 'status': detail.pop('_stage_status', 'success'), 'detail': detail}
            if name == 'validate' and record['status'] == 'failure':
                record['error'] = {'code': 'VALIDATE_FAILED', 'reason': detail['stop_reason']}
            values[name] = value
        except Exception as error:
            record = {'stage': name, 'status': 'failure',
                      'error': {'code': f'{name.upper()}_FAILED', 'type': type(error).__name__}}
        if fatal_on_error and record['status'] != 'success':
            fatal = True
        ended = time.perf_counter()
        record['seconds'] = round(ended - tick, 6)
        if name in ('training', 'logging'):
            record['started_seconds'] = round(tick - started, 6)
            record['finished_seconds'] = round(ended - started, 6)
        record_stage(record)
        return name in values

    def record_stage(record):
        name = record['stage']
        states[name] = record['status']
        report['stages'].append(record)
        _save(folder / f'{name}.json', record)
        with (folder / f'batch_{batch_id}.log').open('a', encoding='utf-8') as log:
            log.write(f"batch={batch_id} execution={execution_id} stage={name} "
                      f"status={record['status']} seconds={record['seconds']}\n")
            if name == 'validate' and 'reason' in record.get('error', {}):
                log.write(f"{record['error']['reason']}\n")
        persist()

    def skip(name, reason):
        record_stage({'stage': name, 'status': 'skipped', 'reason': reason, 'seconds': 0.})

    try:
        operations = [
            ('download', lambda: services.download(urls, batch_id, execution_id, folder),
             lambda v: {'files': {name: {'rows': f.rows, 'bytes': f.bytes, 'sha256': f.sha256}
                                 for name, f in v.files.items()}}),
            ('validate', lambda: services.validate(values['download'], folder), _validation_summary),
            ('clean', lambda: services.clean(values['download'], folder),
             lambda v: {'counts': v[1].to_dict(orient='records')}),
            ('join', lambda: services.join(values['clean'][0], batch_id, folder),
             lambda v: {'rows': len(v.labelled), 'fingerprint': v.fingerprint,
                        'counts': v.report.to_dict(orient='records')}),
        ]
        for name, operation, summary in operations:
            if fatal:
                skip(name, 'UPSTREAM_FAILED')
            else:
                stage(name, operation, summary)
        if not fatal and not prepare_only:
            # A lost connection may occur after commit. Until the loader confirms,
            # report unknown rather than falsely claiming rollback/no stored rows.
            report['data_committed'] = None
            persist()
            stage('load', lambda: services.load(values['clean'][0], batch_id),
                  lambda v: _load_summary(v, batch_id))
            if states['load'] == 'success':
                report['data_committed'] = True
                persist()
                try:
                    services.record_post_load(batch_id, 'pending', execution_id)
                    report['post_load_state'] = 'pending'
                except Exception:
                    report['post_load_pending_record'] = 'failed'
                    fatal = True
            if report['data_committed'] and not fatal:
                stage('cumulative', services.cumulative,
                      lambda v: {'dataset_version': v[1], 'counts': v[2]})
            else:
                skip('cumulative', 'POST_LOAD_RECORD_FAILED' if report['data_committed'] else 'LOAD_NOT_COMMITTED')
            if not fatal:
                with _Publishers(services, batch_id, execution_id, started, folder) as publishers:
                    report['publisher_workers'] = services.publisher_workers
                    train = services.train
                    if publishers.pool is not None:
                        train = publishers.train
                    ok = stage('training', lambda: retrain_after_load(
                        states, values['load'], batch_id, manifest,
                        # Release the raw cumulative frame before worker dispatch.
                        lambda: services.prepare_request(values.pop('cumulative'), folder), train,
                        folder / 'models'), lambda v: _training_summary(v, manifest), fatal_on_error=False)
                    if ok:
                        stage('logging', lambda: publishers.finish(values['training']),
                              _logging_summary, fatal_on_error=False)
                        if 'logging' in values:
                            report['models'] = values['logging']
                    else:
                        skip('logging', 'TRAINING_REPORT_UNAVAILABLE')
            else:
                skip('training', 'UPSTREAM_FAILED')
                skip('logging', 'UPSTREAM_FAILED')
        else:
            for name in STAGES[4:]:
                skip(name, 'UPSTREAM_FAILED' if fatal else 'PREPARE_ONLY')
        required = STAGES[:4] if prepare_only else STAGES
        report['status'] = 'failure'
        if all(states.get(name) == 'success' for name in required):
            report['status'] = 'prepared' if prepare_only else 'success'
        if not prepare_only and not report['models']:
            known = {t['task_id']: t for t in values.get('training', {}).get('tasks', [])}
            report['models'] = [{'task_id': task['id'], 'mandatory': task['mandatory'],
                                 'training_status': known.get(task['id'], {}).get('result', {}).get('status',
                                     'unconfirmed' if states.get('training') == 'failure' else 'skipped'),
                                 'logging_status': 'unconfirmed' if states.get('logging') == 'failure' else 'skipped',
                                 'run_id': None, 'training_seconds': known.get(task['id'], {}).get('seconds'),
                                 'reason': 'NO_VERIFIED_MODEL_REPORT'} for task in manifest['tasks']]
        if report['data_committed']:
            final_state = 'done' if report['status'] == 'success' else 'failed'
            try:
                services.record_post_load(batch_id, final_state, execution_id)
                report['post_load_state'] = final_state
                report['post_load_record'] = 'recorded'
            except Exception:
                report['post_load_record'] = 'failed'
                report['status'] = 'failure'
        persist()
        return report
    finally:
        if callable(services.close):
            try:
                services.close()
            except Exception:
                report['cleanup'] = 'failed'
                report['status'] = 'failure'
                persist()


def _validation_summary(value):
    detail = value.summary()
    if value.fatal:
        detail['_stage_status'] = 'failure'
    return detail


def _load_summary(value, batch_id):
    if value.get('committed') is not True or value.get('batch_id') != batch_id:
        raise ValueError('This batch transaction is not confirmed committed')
    return value


def _training_summary(value, manifest):
    if value.get('status') not in ('success', 'failure') or not value.get('tasks'):
        raise ValueError('Nonempty manifest report required')
    expected = {t['id']: t['mandatory'] for t in manifest['tasks']}
    actual = {t['task_id']: t['mandatory'] for t in value['tasks']}
    if actual != expected or len(value['tasks']) != len(expected):
        raise ValueError('Every manifest task outcome must be retained')
    if any(t['result']['status'] not in ('success', 'failure') for t in value['tasks']):
        raise ValueError('Explicit training outcome required')
    failed = value['status'] == 'failure' or any(
        t['mandatory'] and t['result']['status'] != 'success' for t in value['tasks'])
    return {'_stage_status': 'failure' if failed else 'success',
            'status': value['status'], 'dataset_version': value['dataset_version'],
            'reference_dataset_version': value.get('reference_dataset_version'),
            'promotion_gate': value.get('promotion_gate'),
            'selection_reference': value['selection_reference'],
            'protocol_version': value.get('protocol_version'),
            'reference_sha256': value.get('reference_sha256'),
            'execution': value.get('execution'), 'runner_seconds': value.get('seconds'),
            'partition_seconds': value.get('partition_seconds'),
            'tasks': [{'task_id': t['task_id'], 'mandatory': t['mandatory'],
                       'status': t['result']['status'], 'seconds': t['seconds'],
                       'error_code': _training_error(t['result'])}
                      for t in value['tasks']]}


def _logging_summary(value):
    failed = any(t['mandatory'] and (t['training_status'] != 'success'
                                     or t['logging_status'] != 'success') for t in value)
    return {'_stage_status': 'failure' if failed else 'success', 'models': value}


def _training_error(result):
    code = (result.get('error') or {}).get('code')
    return code if isinstance(code, str) and re.fullmatch('[A-Z0-9_]{1,80}', code) else None


def _log_models(training, services, batch_id, execution_id, *, transport_unavailable=False,
                identify_deferred=True):
    from src.ml.tracking import TrackingError, _inputs

    outcomes = []
    for task in training['tasks']:
        result = task['result']
        item = {'task_id': task['task_id'], 'mandatory': task['mandatory'],
                'training_status': result['status'], 'training_seconds': task['seconds'],
                'logging_status': 'skipped', 'run_id': None, 'training_error_code': _training_error(result)}
        if result['status'] == 'success':
            tick = time.perf_counter()
            phases = None
            context = {'batch_id': batch_id, 'execution_id': execution_id,
                       'task_id': task['task_id'], 'seconds': task['seconds'],
                       'protocol_version': training.get('protocol_version'),
                       'reference_sha256': training.get('reference_sha256'),
                       'selection_reference': training['selection_reference'],
                       'reference_dataset_version': training.get('reference_dataset_version'),
                       'promotion_gate': training.get('promotion_gate')}
            try:
                if transport_unavailable:
                    item.update(logging_status='pending', error={'code': 'TRACKING_TRANSPORT_UNAVAILABLE'})
                    if identify_deferred:
                        item['logging_identity'] = _inputs(result, context)[-1]
                    outcomes.append(item)
                    continue
                receipt = services.log_model(result, context)
                if not isinstance(receipt, dict) or receipt.get('status') != 'success' or not receipt.get('run_id'):
                    raise ValueError('Verified MLflow run receipt required')
                item.update(logging_status='success', run_id=receipt['run_id'], model_uri=receipt.get('model_uri'))
                if receipt.get('logging_identity'):
                    item['logging_identity'] = receipt['logging_identity']
                if 'reused_existing_run' in receipt:
                    item['logging_reused_existing_run'] = receipt['reused_existing_run']
                for key in ('artifact_sha256', 'metrics_verified', 'identity_verified',
                            'original_artifact_verified', 'logged_model_load_verified'):
                    if key in receipt:
                        item[key] = receipt[key]
                phases = receipt.get('phase_seconds')
            except Exception as error:
                item.update(logging_status='failure', error={'code': 'MODEL_LOGGING_FAILED'})
                if isinstance(error, TrackingError):
                    phases = getattr(error, 'phase_seconds', None)
                    if getattr(error, 'logging_identity', None):
                        item['logging_identity'] = error.logging_identity
                    if str(error) == 'TRACKING_TRANSPORT_UNAVAILABLE':
                        transport_unavailable = True
                        item['error']['code'] = str(error)
            if isinstance(phases, dict):
                item['logging_phase_seconds'] = {
                    name: round(value, 6) for name in LOGGING_PHASES
                    if (value := phases.get(name)) is not None
                    and type(value) in (float, int) and math.isfinite(value) and value >= 0
                }
            item['logging_seconds'] = round(time.perf_counter() - tick, 6)
        outcomes.append(item)
    return outcomes


def _publish_one(logger, training, batch_id, execution_id, started):
    from threadpoolctl import threadpool_limits

    tick = time.perf_counter()
    with threadpool_limits(limits=1):
        item, = _log_models(training, SimpleNamespace(log_model=logger), batch_id, execution_id)
    item['publication_started_seconds'] = round(tick - started, 6)
    item['publication_finished_seconds'] = round(time.perf_counter() - started, 6)
    item['publisher_pid'] = os.getpid()
    return item


def _initialize_publisher():
    os.environ.pop('MLFLOW_RUN_ID', None)
    for variable in ('OMP_NUM_THREADS', 'OPENBLAS_NUM_THREADS', 'MKL_NUM_THREADS',
                     'BLIS_NUM_THREADS', 'NUMEXPR_NUM_THREADS'):
        os.environ[variable] = '1'


class _Publishers:
    """The ETL parent owns the queue, outage state and ordered final receipts."""

    def __init__(self, services, batch_id, execution_id, started, folder):
        self.services = services
        self.batch_id = batch_id
        self.execution_id = execution_id
        self.started = started
        self.folder = folder
        self.pool = None
        self.futures = {}
        self.outcomes = {}
        self.waiting = {}
        self.unavailable = False

    def __enter__(self):
        if self.services.publisher_workers:
            self.pool = ProcessPoolExecutor(max_workers=self.services.publisher_workers,
                                            mp_context=multiprocessing.get_context('spawn'),
                                            initializer=_initialize_publisher)
        return self

    def __exit__(self, *_):
        if self.pool is not None:
            self.pool.shutdown(wait=True)
            self._collect(list(self.futures))

    def _defer(self, training):
        item, = _log_models(training, self.services, self.batch_id, self.execution_id,
                            transport_unavailable=True, identify_deferred=False)
        return item

    def _collect(self, done):
        for future in done:
            task_id, training = self.futures.pop(future)
            try:
                item = future.result()
            except (Exception, SystemExit):
                item = self._defer(training)
                item.update(logging_status='failure', error={'code': 'PUBLISHER_WORKER_FAILED'})
            self.outcomes[task_id] = item
            self.unavailable |= item.get('error', {}).get('code') in {
                'TRACKING_TRANSPORT_UNAVAILABLE', 'PUBLISHER_WORKER_FAILED'}
            _save(self.folder / f'publication-{task_id}.json', item)

    def _pump(self, blocking=False):
        if self.futures:
            done = (wait(self.futures, return_when=FIRST_COMPLETED).done if blocking else
                    [future for future in self.futures if future.done()])
            self._collect(done)
        while self.waiting and len(self.futures) < self.services.publisher_workers:
            task_id = next(iter(self.waiting))
            training = self.waiting.pop(task_id)
            if self.unavailable:
                self.outcomes[task_id] = self._defer(training)
            else:
                try:
                    future = self.pool.submit(_publish_one, self.services.log_model, training,
                                              self.batch_id, self.execution_id, self.started)
                    self.futures[future] = (task_id, training)
                except (RuntimeError, OSError):
                    self.unavailable = True
                    self.outcomes[task_id] = self._defer(training)
                    self.outcomes[task_id]['error']['code'] = 'PUBLISHER_NOT_STARTED'

    def train(self, manifest, request, output_dir):
        config = request.evaluation_config
        metadata = {key: config.get(key) for key in (
            'protocol_version', 'reference_sha256', 'selection_reference', 'promotion_gate')}
        metadata['reference_dataset_version'] = config.get('dataset_version')

        def completed(task):
            task_id = task['task_id']
            if task_id not in self.waiting and task_id not in self.outcomes and all(
                    task_id != key for key, _ in self.futures.values()):
                self.waiting[task_id] = {**metadata, 'tasks': [task]}
            self._pump()

        return self.services.train(manifest, request, output_dir,
                                   on_complete=completed, on_idle=self._pump)

    def finish(self, training):
        if self.pool is None:
            return _log_models(training, self.services, self.batch_id, self.execution_id)
        while self.waiting or self.futures:
            self._pump(blocking=True)
        outcomes = []
        for task in training['tasks']:
            item = self.outcomes.get(task['task_id'])
            if item is None:
                item = self._defer({**training, 'tasks': [task]})
                if item['logging_status'] == 'pending':
                    item['error']['code'] = 'PUBLISHER_NOT_STARTED'
            outcomes.append(item)
        return outcomes


def _resolve(value):
    module, function = value.split(':')
    if not module.startswith('src.') or not re.fullmatch(r'src(?:\.[a-zA-Z_]\w*)+', module):
        raise ValueError('Reviewed project adapter required')
    result = getattr(importlib.import_module(module), function)
    if not callable(result):
        raise ValueError('Adapter is not callable')
    return result


def _check_practice_target(engine, schema):
    """Verify actual database and labelled view metadata using only read queries."""
    from sqlalchemy import text

    with engine.connect() as connection:
        if connection.execute(text('SELECT DATABASE()')).scalar_one() != schema:
            raise ValueError('Connected database differs from the authorized practice schema')
        definition = connection.execute(text(
            "SELECT VIEW_DEFINITION FROM information_schema.VIEWS "
            "WHERE TABLE_SCHEMA = :schema AND TABLE_NAME = 'labelled_orders'"),
            {'schema': schema}).scalar_one_or_none()
        dependencies = set(connection.execute(text(
            "SELECT TABLE_SCHEMA, TABLE_NAME FROM information_schema.VIEW_TABLE_USAGE "
            "WHERE VIEW_SCHEMA = :schema AND VIEW_NAME = 'labelled_orders'"), {'schema': schema}))
    if not definition or dependencies != {(schema, name) for name in ('orders', 'labels', 'customer_snapshots')}:
        raise ValueError('Practice labelled_orders view does not use the expected local tables')
    return hashlib.sha256(definition.encode()).hexdigest()


PUBLISHER_BYTES = 1024 ** 3


def _outer_training_admission(requested, task_count, publishers, inner_workers):
    from src.ml.runner import ManifestError, available_memory, execution_policy

    memory = available_memory()
    for outer, preferred_children in ((requested, inner_workers), (2, inner_workers), (2, 0)):
        # Include the desired Titus children as well as the two-GiB allowance
        # per outer worker and the runner's two-GiB host headroom.
        required = (2 * outer + 2 + publishers + preferred_children) * PUBLISHER_BYTES
        if memory is None or memory < required:
            continue
        try:
            policy = execution_policy(outer, task_count, reserved_cpus=publishers)
        except ManifestError:
            continue
        if policy['workers'] == outer and policy['native_threads'] >= preferred_children + 1:
            return outer, {'requested': requested, 'admitted': outer,
                           'available_memory_bytes': memory, 'required_memory_bytes': required,
                           'requested_memory_bytes': (2 * requested + 2 + publishers + inner_workers)
                           * PUBLISHER_BYTES}
    raise ManifestError('Insufficient measured CPU or RAM for the requested training and publication budget')


def _publisher_budget(requested, workers, task_count):
    from src.ml.runner import ManifestError, available_memory, execution_policy

    baseline = execution_policy(workers, task_count)
    memory = available_memory() if requested else None
    # Allow one GiB per publisher for packaging and reload, two GiB per
    # training worker, and two GiB host headroom as in the runner.
    for count in range(requested, 0, -1):
        if memory is None or memory < (2 * baseline['workers'] + 2 + count) * PUBLISHER_BYTES:
            continue
        try:
            policy = execution_policy(workers, task_count, reserved_cpus=count)
        except ManifestError:
            continue
        if policy['workers'] == baseline['workers'] and policy['native_threads'] is not None:
            return count
    return 0


def build_services(args, execution_id):
    from src.etl.cli import download_batch
    from src.data.validate import validate_batch, write_report
    from src.etl.clean_incoming import clean_incoming
    from src.etl.join_incoming import join_incoming

    def validation(downloaded, folder):
        result = validate_batch(downloaded.folder, downloaded.batch_id)
        write_report(result, folder / 'validation')
        return result

    services = Services(
        download=lambda urls, batch, execution, folder: download_batch(
            urls, batch, execution, out_dir=folder / 'incoming', timeout=args.timeout),
        validate=validation,
        clean=lambda downloaded, folder: clean_incoming(downloaded.folder, downloaded.batch_id, folder / 'clean'),
        join=lambda cleaned, batch, folder: join_incoming(cleaned, batch, folder / 'joined'))
    if args.prepare_only:
        return services, None
    # Resolve all infrastructure adapters/config before downloading or loading.
    from src.db.connection import get_engine
    from src.db.load import load_cleaned_batch, load_counts, batch_state, record_post_load
    from src.db.training_data import load_training_data
    from src.ml.runner import execution_policy, load_manifest, run_manifest, worker_count
    workers = worker_count()
    practice_schema = getattr(args, 'practice_schema', None)
    if practice_schema is not None and not re.fullmatch(r'spbuy_[a-z0-9_]{1,58}', practice_schema):
        raise ValueError('An isolated practice schema name is required')
    prepare = _resolve(args.partition_entrypoint)
    log_model = _resolve(args.logging_entrypoint)
    config = json.loads(args.evaluation_config.read_text(encoding='utf-8'))
    if 'model_workers' in config:
        raise ValueError('Set inner workers on the Titus V2 manifest task, not in shared configuration')
    if args.partition_entrypoint == 'src.ml.cumulative_partitions:prepare_request':
        from src.ml.cumulative_partitions import validate_partition_context
        validate_partition_context(config, args.reference_dir)
    manifest = load_manifest(args.manifest)
    execution_policy(workers, len(manifest['tasks']))
    read_profile = getattr(args, 'rds_read_profile', 'standard')
    if read_profile != 'standard':
        from src.db.connection import validate_read_profile
        validate_read_profile(read_profile)
    holder = {}

    def engine():
        if 'engine' not in holder:
            holder['engine'] = get_engine()
        return holder['engine']

    def read_engine():
        if read_profile == 'standard':
            return engine()
        if 'read_engine' not in holder:
            holder['read_engine'] = get_engine(read_profile=read_profile)
        return holder['read_engine']

    def load(cleaned, batch):
        writer = engine()
        target = {}
        if practice_schema is not None:
            view_hash = _check_practice_target(writer, practice_schema)
            reader = read_engine()
            if reader is not writer and _check_practice_target(reader, practice_schema) != view_hash:
                raise ValueError('Read and write connections expose different practice views')
            target = {'practice_schema': practice_schema, 'labelled_orders_view_sha256': view_hash}
        report = load_cleaned_batch(writer, cleaned, batch, source=f'etl:{execution_id}')
        committed = batch_state(writer, batch)[0] == 'loaded'
        return {'batch_id': batch, 'committed': committed, 'counts': load_counts(report, batch), **target}

    services.load = load

    def cumulative():
        phases = {}
        data, version, report = load_training_data(read_engine(), phases=phases)
        return data, version, {**report, 'read_profile': read_profile,
                               'read_phase_seconds': {key: round(value, 6)
                                                      for key, value in phases.items()}}

    def close():
        for resource in holder.values():
            resource.dispose()

    services.cumulative = cumulative
    partition_seconds = None

    def prepare_request(data, folder):
        nonlocal partition_seconds
        started = time.perf_counter()
        request = prepare(data, config, args.reference_dir, folder / 'models')
        partition_seconds = round(time.perf_counter() - started, 6)
        return request

    services.prepare_request = prepare_request

    def check_resources(publishers):
        inner = max(task.get('inner_workers', 0) for task in manifest['tasks'])
        return _outer_training_admission(workers, len(manifest['tasks']),
                                         publishers, inner)

    def train(manifest, request, output_dir, *, on_complete=None, on_idle=None):
        admission = services.publisher_workers if on_complete is not None else 0
        outer = workers
        outer_admission = None
        if workers == 3:
            outer, outer_admission = check_resources(admission)
        options = {'workers': outer}
        if admission:
            options.update(on_complete=on_complete, on_idle=on_idle, reserved_cpus=admission,
                           reserved_bytes=admission * PUBLISHER_BYTES)
        result = run_manifest(manifest, request, output_dir, **options)
        if outer_admission is not None:
            result['execution']['outer_admission'] = outer_admission
        result['promotion_gate'] = request.evaluation_config.get('promotion_gate')
        result['reference_dataset_version'] = config.get('dataset_version')
        result['partition_seconds'] = partition_seconds
        _save(output_dir / 'summary.json', result)
        return result

    services.train = train
    services.log_model = log_model
    requested_publishers = getattr(args, 'publisher_workers', 2)
    services.publisher_workers = _publisher_budget(requested_publishers, workers, len(manifest['tasks']))
    if workers == 3 and services.publisher_workers < requested_publishers:
        # Prefer retaining the configured publisher count on a smaller
        # training budget before falling back to fewer publishers.
        services.publisher_workers = _publisher_budget(requested_publishers, 2, len(manifest['tasks']))
    if workers == 3:
        services.resource_preflight = lambda: check_resources(services.publisher_workers)
    services.record_post_load = lambda batch, status, execution: record_post_load(
        engine(), batch, 'retrain_and_log', status, f'execution_id={execution}')
    services.close = close
    return services, manifest


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('customers', 'orders', 'labels'):
        parser.add_argument(f'--{name}-url', required=True)
    parser.add_argument('--batch-id', required=True)
    parser.add_argument('--output-root', type=Path, default=Path('artifacts/etl'))
    parser.add_argument('--timeout', type=float, default=30)
    parser.add_argument('--prepare-only', action='store_true')
    parser.add_argument('--manifest', type=Path, default=Path('config/model_tasks.yaml'))
    parser.add_argument('--evaluation-config', type=Path)
    parser.add_argument('--reference-dir', type=Path)
    parser.add_argument('--practice-schema', help='Verify an authorized isolated schema and view before loading')
    parser.add_argument('--publisher-workers', type=int, choices=(0, 1, 2), default=2,
                        help='Maximum overlapping publication processes; 0 publishes serially after training')
    parser.add_argument('--rds-read-profile', choices=['standard','compressed'], default='standard',
                        help='Cumulative-read transport; compressed needs the reviewed optional native connector')
    parser.add_argument('--partition-entrypoint', default='src.ml.cumulative_partitions:prepare_request',
                        help='PBI-18/32 adapter: prepare(cumulative, config, refs, artifact_dir)')
    parser.add_argument('--logging-entrypoint', default='src.ml.tracking:log_model',
                        help='PBI-35 adapter: log_model(result, context) -> verified receipt')
    args = parser.parse_args(argv)
    if not args.prepare_only and not all((args.evaluation_config, args.reference_dir,
                                          args.partition_entrypoint, args.logging_entrypoint)):
        parser.error('Full mode requires evaluation config and reference directory; both adapters must be available')
    execution = new_execution_id()
    try:
        services, manifest = build_services(args, execution)
        urls = {name: getattr(args, f'{name}_url') for name in ('customers', 'orders', 'labels')}
        report = run_pipeline(urls, args.batch_id, execution, args.output_root,
                              services, manifest, args.prepare_only)
    except Exception as error:
        print(json.dumps({'status': 'failure', 'error': {'code': 'ETL_SETUP_FAILED',
                                                       'type': type(error).__name__}}))
        return 2
    print(json.dumps(report, indent=2, allow_nan=False))
    return 0 if report['status'] in ('success', 'prepared') else 1


if __name__ == '__main__':
    raise SystemExit(main())

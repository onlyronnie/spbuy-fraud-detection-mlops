"""Run reviewed repository model tasks through the shared contract, retaining failures.

The upstream caller resolves approved partitions/provenance; this module never
opens the final-test reference, selects models or alters a registry/champion.
"""

import argparse
from concurrent.futures import FIRST_COMPLETED, ProcessPoolExecutor, wait
from concurrent.futures.process import BrokenProcessPool
from contextlib import nullcontext
from copy import deepcopy
from dataclasses import replace
import hashlib
import importlib
import json
from importlib.metadata import version
import multiprocessing
import os
import pickle
import platform
from pathlib import Path
import re
import subprocess
import time
from tempfile import TemporaryDirectory

import joblib
import pandas as pd
from threadpoolctl import threadpool_limits
import yaml

from src.ml.training_contract import (ContractError, TrainingRequest, failure_result,
                                      validate_request, validate_result)

OWNERS = {'veron', 'elan', 'titus', 'shajesh'}
TASK_FIELDS = {'id', 'student_id', 'model_version', 'stage', 'entrypoint', 'mandatory'}


class ManifestError(ValueError):
    pass


class UniqueKeyLoader(yaml.SafeLoader):
    """Reject YAML keys that would otherwise silently overwrite another value."""


def _mapping(loader, node, deep=False):
    result = {}
    for key_node, value_node in node.value:
        key = loader.construct_object(key_node, deep=deep)
        if not isinstance(key, str) or key in result:
            raise ManifestError('Manifest keys must be unique strings')
        result[key] = loader.construct_object(value_node, deep=deep)
    return result


UniqueKeyLoader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _mapping)


def load_manifest(path):
    manifest = yaml.load(path.read_text(encoding='utf-8'), Loader=UniqueKeyLoader)
    validate_manifest(manifest)
    return manifest


def validate_manifest(manifest):
    if not isinstance(manifest, dict) or set(manifest) != {'schema_version', 'mode', 'tasks'}:
        raise ManifestError('Expected schema_version, mode and tasks')
    if type(manifest['schema_version']) is not int or manifest['schema_version'] != 1:
        raise ManifestError('Unsupported manifest schema')
    if manifest['mode'] not in ('production', 'demonstration'):
        raise ManifestError('Explicit production/demonstration mode required')
    tasks = manifest['tasks']
    if not isinstance(tasks, list) or not tasks:
        raise ManifestError('Nonempty model task list required')
    seen = set()
    versions = set()
    for task in tasks:
        if (not isinstance(task, dict) or not TASK_FIELDS <= set(task)
                or set(task) - TASK_FIELDS - {'native_threads', 'dispatch_priority', 'inner_workers'}):
            raise ManifestError('Unexpected or missing task fields')
        for key, minimum in (('native_threads', 1), ('dispatch_priority', 0), ('inner_workers', 1)):
            if key in task and (type(task[key]) is not int or task[key] < minimum):
                raise ManifestError(f'Invalid task {key}')
        if not isinstance(task['id'], str) or not re.fullmatch(r'[a-z0-9][a-z0-9_-]{0,63}', task['id']):
            raise ManifestError('Safe unique task ID required')
        if task['id'] in seen:
            raise ManifestError('Duplicate task ID')
        seen.add(task['id'])
        for name in ('student_id', 'model_version', 'stage'):
            if not isinstance(task[name], str) or not task[name].strip():
                raise ManifestError('Task identity and entrypoint must be nonempty strings')
        if not re.fullmatch(r'v[1-9][0-9]*', task['stage']):
            raise ManifestError('Model stage must be v1, v2 or a later version')
        identity = (task['student_id'], task['model_version'])
        if identity in versions:
            raise ManifestError('Duplicate student/model version')
        versions.add(identity)
        if type(task['mandatory']) is not bool:
            raise ManifestError('mandatory must be a Boolean')
        prefix = 'src.ml.models.' if manifest['mode'] == 'production' else 'scripts.demo_model_runner:'
        entrypoint = task['entrypoint']
        if 'inner_workers' in task and (entrypoint != 'src.ml.models.titus_v2:train'
                                        or task['inner_workers'] > 5 or task.get('native_threads') != 1):
            raise ManifestError('Inner workers require Titus V2, a one-thread parent and at most five children')
        if entrypoint is None:
            if manifest['mode'] != 'production' or task['model_version'] != 'unassigned':
                raise ManifestError('Only an unassigned production slot may omit the entrypoint')
        elif (task['model_version'] == 'unassigned' or not isinstance(entrypoint, str)
              or not entrypoint.startswith(prefix) or not re.fullmatch(
                  r'[a-zA-Z_]\w*(?:\.[a-zA-Z_]\w*)*:[a-zA-Z_]\w*', entrypoint)):
            raise ManifestError('Entrypoint must name a reviewed project model function')
        if manifest['mode'] == 'production' and task['student_id'] not in OWNERS:
            raise ManifestError('Production task must name one of the four students')
        if manifest['mode'] == 'production' and not task['mandatory']:
            raise ManifestError('Every contributed production model must be mandatory')
    if manifest['mode'] == 'production':
        slots = {(task['student_id'], task['stage']) for task in tasks}
        if not {(owner, stage) for owner in OWNERS for stage in ('v1', 'v2')} <= slots:
            raise ManifestError('All four students must have mandatory V1 and V2 slots')


def resolve_entrypoint(value):
    module, function = value.split(':')
    entrypoint = getattr(importlib.import_module(module), function)
    if not callable(entrypoint):
        raise ContractError('Entrypoint is not callable')
    return entrypoint


def _validate_success(result, request):
    artifact = Path(result['artifact']['path']).resolve()
    if request.artifact_dir.resolve() not in artifact.parents or not artifact.is_file():
        raise ContractError('Fitted artifact must be inside this task output directory')
    with artifact.open('rb') as handle:
        if hashlib.file_digest(handle, 'sha256').hexdigest() != result['artifact']['sha256']:
            raise ContractError('Fitted artifact hash mismatch')
    # Only reviewed repository entrypoints are imported. Never load an arbitrary remote pickle.
    fitted = joblib.load(artifact)
    if not callable(getattr(fitted, 'predict', None)):
        raise ContractError('Fitted artifact has no prediction interface')
    metrics = result['metrics']
    tn, fp, fn, tp = (metrics[k] for k in ('true_negatives', 'false_positives',
                                         'false_negatives', 'true_positives'))
    if tn + fp + fn + tp != len(request.selection) or tp + fn != int(request.selection.is_fraud.sum()):
        raise ContractError('Confusion counts do not match selection rows/classes')
    expected = {'precision': tp / (tp + fp) if tp + fp else 0.,
                'recall': tp / (tp + fn) if tp + fn else 0.,
                'f1': 2 * tp / (2 * tp + fp + fn) if 2 * tp + fp + fn else 0.}
    if any(abs(metrics[k] - value) > 1e-10 for k, value in expected.items()):
        raise ContractError('Fraud metrics do not match confusion counts')


_worker_threads = None


def _task_threads(task):
    if _worker_threads is None:
        return 1 if 'resource_reservation' in task else None
    return min(_worker_threads, task.get('native_threads', _worker_threads))


def _run_task(task, template, output_dir):
    task_started = time.perf_counter()
    config = deepcopy(template.evaluation_config)
    if 'resource_reservation' in task:
        config['model_workers'] = task['resource_reservation']['effective_inner_workers']
    request = replace(template, student_id=task['student_id'], model_version=task['model_version'],
                      train=template.train.copy(deep=True), selection=template.selection.copy(deep=True),
                      evaluation_config=deepcopy(config),
                      artifact_dir=output_dir / task['id'])
    try:
        learner = resolve_entrypoint(task['entrypoint']) if task['entrypoint'] else None
    except (ImportError, AttributeError, ContractError):
        result = failure_result(request, 'ENTRYPOINT_UNAVAILABLE')
    except (Exception, SystemExit):
        result = failure_result(request, 'ENTRYPOINT_IMPORT_FAILED')
    else:
        try:
            threads = _task_threads(task)
            with (threadpool_limits(limits=threads) if threads else nullcontext()):
                result = learner(request) if learner is not None else failure_result(request, 'IMPLEMENTATION_MISSING')
            validate_result(result)
            expected_identity = {'student_id': task['student_id'], 'model_version': task['model_version'],
                                 'dataset_version': template.dataset_version,
                                 'demonstration': template.demonstration}
            for key, expected in expected_identity.items():
                if result[key] != expected:
                    raise ContractError('Returned identity does not match request')
            if (not request.train.equals(template.train) or not request.selection.equals(template.selection)
                    or request.evaluation_config != config):
                raise ContractError('Model task mutated its supplied partitions or protocol')
            if result['status'] == 'success':
                _validate_success(result, request)
            json.dumps(result, allow_nan=False)
        except ContractError:
            result = failure_result(replace(template, student_id=task['student_id'],
                                            model_version=task['model_version']), 'INVALID_TASK_RESULT')
        except (Exception, SystemExit):
            # Do not publish raw exception messages containing rows, paths or credentials.
            # KeyboardInterrupt still aborts promptly; hung-process timeouts are not claimed.
            result = failure_result(replace(template, student_id=task['student_id'],
                                            model_version=task['model_version']), 'TASK_EXCEPTION')
    elapsed = round(time.perf_counter() - task_started, 6)
    outcome = {'task_id': task['id'], 'mandatory': task['mandatory'],
               'entrypoint': task['entrypoint'], 'seconds': elapsed, 'result': result}
    if 'resource_reservation' in task:
        outcome['resource_reservation'] = task['resource_reservation']
    return outcome


def worker_count(workers=None):
    value = os.environ.get('SPBUY_MODEL_WORKERS', '1') if workers is None else workers
    if type(value) is not int and (not isinstance(value, str) or not value.isascii() or not value.isdecimal()):
        raise ManifestError('Model workers must be a positive integer')
    count = int(value)
    if count < 1:
        raise ManifestError('Model workers must be a positive integer')
    return count


def _memory():
    try:
        import psutil
        info = psutil.Process().memory_info()
        return {'rss_bytes': info.rss, 'peak_working_set_bytes': getattr(info, 'peak_wset', None),
                'private_commit_bytes': getattr(info, 'private', None)}
    except (ImportError, OSError):
        return {'rss_bytes': None, 'peak_working_set_bytes': None}


def _initialize_worker(transfer_path, started, native_threads):
    global _worker_input, _worker_init, _worker_threads, _dispatch_started
    _worker_threads = native_threads
    _dispatch_started = started
    reading = time.perf_counter()
    with transfer_path.open('rb') as handle:
        _worker_input = pickle.load(handle)
    ready = time.perf_counter()
    _worker_init = {'pid': os.getpid(), 'ready_seconds': round(ready - started, 6),
                    'input_read_seconds': round(ready - reading, 6), 'after_input': _memory()}


def _worker_task(run_task, task, output_dir):
    # Apply the limit to already-loaded libraries. The model call reapplies it
    # after importing the learner, which may load additional native libraries.
    threads = _task_threads(task)
    started = time.perf_counter()
    with threadpool_limits(limits=threads):
        outcome = run_task(task, _worker_input, output_dir)
    outcome['native_threads'] = threads
    outcome['worker'] = {**_worker_init, 'after_task': _memory(),
                         'task_started_offset_seconds': round(started - _dispatch_started, 6),
                         'task_finished_offset_seconds': round(time.perf_counter() - _dispatch_started, 6)}
    return outcome


def available_cpus():
    for getter in (getattr(os, 'process_cpu_count', None),
                   lambda: len(os.sched_getaffinity(0)), os.cpu_count):
        if getter is not None:
            try:
                count = getter()
            except (AttributeError, OSError, NotImplementedError):
                continue
            if count:
                return count
    return 1


def execution_policy(workers, task_count, *, reserved_cpus=0):
    cpus = available_cpus() - reserved_cpus
    if cpus < 1:
        raise ManifestError('No CPU budget remains for training')
    effective = min(workers, task_count, cpus, 61 if os.name == 'nt' else task_count)
    threads = cpus // effective if effective > 1 else None
    override = os.environ.get('SPBUY_MODEL_NATIVE_THREADS')
    if override is not None:
        if threads is None or not override.isascii() or not override.isdecimal() or not 1 <= int(override) <= threads:
            raise ManifestError('Native thread override requires parallel execution and must fit the CPU budget')
        threads = int(override)
    return {'requested_workers': workers, 'workers': effective, 'available_cpus': cpus,
            'native_threads': threads, 'native_thread_policy': (
                'serial_library_default' if threads is None else 'override' if override else 'allocated'),
            'start_method': 'spawn' if effective > 1 else 'serial',
            'input_serialization_seconds': None, 'input_serialized_bytes': None}


def available_memory():
    try:
        import psutil
        return psutil.virtual_memory().available
    except (ImportError, OSError):
        return None


def reserve_inner_workers(task, execution, available_bytes):
    """Reserve conservatively for the lifetime of the outer pool, including idle Loky children."""
    requested = task['inner_workers']
    slot = execution['native_threads'] or execution['available_cpus']
    gib = 1024 ** 3
    # Outer allowance covers the worker's input, copies and fit. Keep a host
    # margin and allow 1 GiB per child. These are admission estimates, not limits.
    outer_bytes = execution['workers'] * 2 * gib
    headroom_bytes = 2 * gib
    memory_workers = 0 if available_bytes is None else max(0, (available_bytes - outer_bytes - headroom_bytes) // gib)
    workers = min(requested, slot - 1, memory_workers)
    effective = workers if workers >= 2 else 1
    children = effective if effective > 1 else 0
    return {'requested_inner_workers': requested, 'effective_inner_workers': effective,
            'parent_native_threads': 1, 'child_native_threads': 1 if children else 0,
            'reserved_cpu_threads': 1 + children, 'slot_cpu_threads': slot,
            'available_memory_bytes': available_bytes, 'outer_memory_allowance_bytes': outer_bytes,
            'host_headroom_bytes': headroom_bytes, 'reserved_child_memory_bytes': children * gib,
            'limited_by_cpu': requested > slot - 1, 'limited_by_memory': requested > memory_workers}


def _execute_tasks(tasks, template, output_dir, workers, run_task, retain, unfinished,
                   *, reserved_cpus=0, reserved_bytes=0, on_idle=None):
    """Bound submitted work and retain completed outcomes in the parent process."""
    execution = execution_policy(workers, len(tasks), reserved_cpus=reserved_cpus)
    if any('inner_workers' in task for task in tasks):
        available = available_memory()
        if available is not None:
            available = max(0, available - reserved_bytes)
        reserved = []
        for task in tasks:
            if 'inner_workers' in task:
                reservation = reserve_inner_workers(task, execution, available)
                available = None if available is None else available - reservation['reserved_child_memory_bytes']
                task = {**task, 'resource_reservation': reservation}
            reserved.append(task)
        tasks = reserved
    effective = execution['workers']
    if effective == 1:
        for task in tasks:
            outcome = run_task(task, template, output_dir)
            outcome['native_threads'] = _task_threads(task)
            outcome['worker'] = {'pid': os.getpid(), 'after_task': _memory()}
            retain(outcome)
    else:
        # Each spawned worker reads one snapshot and reuses it for its jobs.
        # No credentials, final-test reference or service clients are sent.
        with TemporaryDirectory(prefix='.runner-input-', dir=output_dir) as folder:
            path = Path(folder) / 'prepared.pkl'
            try:
                tick = time.perf_counter()
                with path.open('wb') as handle:
                    pickle.dump(template, handle, protocol=pickle.HIGHEST_PROTOCOL)
                execution.update(input_serialized_bytes=path.stat().st_size,
                                 input_serialization_seconds=round(time.perf_counter() - tick, 6))
            except (OSError, pickle.PickleError, TypeError, AttributeError):
                for task in tasks:
                    retain(unfinished(task, 'INPUT_TRANSFER_FAILED'))
            else:
                ordered = sorted(tasks, key=lambda task: -task.get('dispatch_priority', 0))
                execution['dispatch_order'] = [task['id'] for task in ordered]
                remaining = iter(ordered)
                with ProcessPoolExecutor(max_workers=effective, mp_context=multiprocessing.get_context('spawn'),
                                         initializer=_initialize_worker, initargs=(path, time.perf_counter(), execution['native_threads'])) as pool:
                    futures = {}
                    pool_broken = False

                    def submit():
                        nonlocal pool_broken
                        task = next(remaining, None)
                        if task is not None:
                            try:
                                futures[pool.submit(_worker_task, run_task, task, output_dir)] = task
                            except (BrokenProcessPool, OSError):
                                pool_broken = True
                                retain(unfinished(task, 'TASK_NOT_STARTED'))

                    for _ in range(effective):
                        if not pool_broken:
                            submit()
                    while futures:
                        completed, _ = wait(futures, return_when=FIRST_COMPLETED,
                                            timeout=0.25 if on_idle is not None else None)
                        if on_idle is not None:
                            on_idle()
                        for future in completed:
                            task = futures.pop(future)
                            try:
                                outcome = future.result()
                            except BrokenProcessPool:
                                pool_broken = True
                                outcome = unfinished(task, 'WORKER_POOL_BROKEN')
                            except (Exception, SystemExit):
                                outcome = unfinished(task, 'WORKER_TASK_FAILED')
                            retain(outcome)
                        for _ in completed:
                            if not pool_broken:
                                submit()
                    if pool_broken:
                        for task in remaining:
                            retain(unfinished(task, 'TASK_NOT_STARTED'))
    execution['parent_memory_after_tasks'] = _memory()
    return execution


def run_manifest(manifest, template, output_dir, *, workers=None, on_complete=None,
                 reserved_cpus=0, reserved_bytes=0, on_idle=None):
    validate_manifest(manifest)
    validate_request(template)
    if 'model_workers' in template.evaluation_config:
        raise ManifestError('Set inner workers on the Titus V2 manifest task, not in shared configuration')
    if template.demonstration != (manifest['mode'] == 'demonstration'):
        raise ManifestError('Manifest and request demonstration modes must match')
    workers = worker_count(workers)
    execution_policy(workers, len(manifest['tasks']), reserved_cpus=reserved_cpus)
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=False)
    started = time.perf_counter()
    completed = {}

    def retain(outcome):
        task_id = outcome['task_id']
        (output_dir / f'{task_id}.json').write_text(
            json.dumps(outcome, indent=2, allow_nan=False), encoding='utf-8')
        completed[task_id] = outcome
        if on_complete is not None and outcome['result']['status'] == 'success':
            on_complete(outcome)

    def unfinished(task, code):
        request = replace(template, student_id=task['student_id'], model_version=task['model_version'])
        return {'task_id': task['id'], 'mandatory': task['mandatory'], 'entrypoint': task['entrypoint'],
                'seconds': None, 'native_threads': None, 'result': failure_result(request, code)}

    execution = _execute_tasks(manifest['tasks'], template, output_dir, workers, _run_task,
                               retain, unfinished, reserved_cpus=reserved_cpus,
                               reserved_bytes=reserved_bytes, on_idle=on_idle)
    outcomes = [completed[task['id']] for task in manifest['tasks']]
    report = {'schema_version': 1, 'status': 'failure' if any(
        t['mandatory'] and t['result']['status'] == 'failure' for t in outcomes) else 'success',
        'demonstration': template.demonstration, 'dataset_version': template.dataset_version,
        'selection_reference': template.evaluation_config['selection_reference'],
        'protocol_version': template.evaluation_config.get('protocol_version'),
        'reference_sha256': template.evaluation_config.get('reference_sha256'),
        'seconds': round(time.perf_counter() - started, 6), 'execution': execution, 'tasks': outcomes}
    (output_dir / 'summary.json').write_text(json.dumps(report, indent=2, allow_nan=False), encoding='utf-8')
    return report


def load_input_bundle(path, output_dir):
    """Read caller-resolved approved TRAIN/SELECTION only; never accept a final-test input.

    Hashes establish unchanged transport, not approval authenticity. The upstream
    PBI-18/32 caller remains responsible for reference membership/provenance.
    """
    bundle = json.loads(path.read_text(encoding='utf-8'))
    if set(bundle) != {'train', 'selection', 'evaluation_config', 'seed', 'dataset_version'}:
        raise ContractError('Expected an approved train/selection bundle without final-test data')
    frames = []
    for name in ('train', 'selection'):
        spec = bundle[name]
        source = (path.parent / spec['path']).resolve()
        with source.open('rb') as handle:
            if hashlib.file_digest(handle, 'sha256').hexdigest() != spec['sha256']:
                raise ContractError('Input bundle hash mismatch')
        frame = pd.read_csv(source, dtype={'country_code': 'string', 'order_id': 'string',
                                          'customer_id': 'string'})
        frames.append(frame)
    request = TrainingRequest('runner', 'manifest', *frames, bundle['evaluation_config'],
                              bundle['seed'], bundle['dataset_version'], Path(output_dir), False)
    validate_request(request)
    return request


def _timing_metadata(manifest_path, input_bundle):
    root = Path(__file__).resolve().parents[2]
    def git(*args):
        return subprocess.check_output(['git', '-C', str(root), *args],
                                       text=True, stderr=subprocess.DEVNULL).strip()

    revision = git('rev-parse', 'HEAD')
    if git('status', '--porcelain', '--untracked-files=no'):
        raise ManifestError('Commit code changes before recording timing evidence')
    return {'code_revision': revision,
            'manifest_sha256': hashlib.sha256(manifest_path.read_bytes()).hexdigest(),
            'input_bundle_sha256': hashlib.sha256(input_bundle.read_bytes()).hexdigest() if input_bundle else None,
            'environment': {'platform': platform.platform(), 'python': platform.python_version(),
                            'logical_cpus': os.cpu_count(),
                            'packages': {name: version(name) for name in
                                         ('pandas', 'numpy', 'scikit-learn', 'joblib', 'PyYAML')}}}


def main(argv=None):
    started = time.perf_counter()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--manifest', type=Path, default=Path('config/model_tasks.yaml'))
    parser.add_argument('--input-bundle', type=Path, help='Approved caller-resolved train/selection bundle')
    parser.add_argument('--output-dir', type=Path, required=True)
    parser.add_argument('--demonstration', action='store_true')
    parser.add_argument('--workers', type=int, help='Model processes (default: SPBUY_MODEL_WORKERS or 1)')
    parser.add_argument('--record-timing', action='store_true', help='Save revision, environment and wall time')
    args = parser.parse_args(argv)
    try:
        timing = _timing_metadata(args.manifest, args.input_bundle) if args.record_timing else None
        manifest = load_manifest(args.manifest)
        input_started = time.perf_counter()
        if args.demonstration:
            from scripts.demo_training_contract import example_request
            request = example_request(args.output_dir)
        else:
            if not args.input_bundle:
                parser.error('--input-bundle required for production')
            request = load_input_bundle(args.input_bundle, args.output_dir)
        input_seconds = round(time.perf_counter() - input_started, 6)
        report = run_manifest(manifest, request, args.output_dir, workers=args.workers)
        if timing is not None:
            report['timing'] = {**timing, 'input_load_seconds': input_seconds,
                                'train_rows': len(request.train), 'selection_rows': len(request.selection),
                                'wall_seconds': round(time.perf_counter() - started, 6)}
            (args.output_dir / 'summary.json').write_text(
                json.dumps(report, indent=2, allow_nan=False), encoding='utf-8')
    except (ValueError, OSError, subprocess.CalledProcessError, yaml.YAMLError):
        print(json.dumps({'status': 'failure', 'error': {'code': 'INVALID_RUN_INPUT'}}))
        return 2
    print(json.dumps(report, indent=2, allow_nan=False))
    return 0 if report['status'] == 'success' else 1


if __name__ == '__main__':
    raise SystemExit(main())

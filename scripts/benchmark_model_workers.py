"""Profile bounded runner dispatch with four real model refits on approved training only."""

import argparse
import json
import os
from pathlib import Path
from threading import Event, Thread
import time

from scripts.titus_data import load_partitions
from src.ml.features import build_features
from src.ml.models import elan_v1, elan_v2, titus_v1, titus_v2
from src.ml.runner import _execute_tasks, _timing_metadata


def refit(task, template, _output_dir):
    features, labels, seed = template
    factories = {'elan-v1': elan_v1.make_pipeline,
                 'elan-v2': lambda seed: elan_v1.make_pipeline(seed, elan_v2.SETTINGS),
                 'titus-v1': titus_v1.make_pipeline, 'titus-v2': titus_v2.make_pipeline}
    started = time.perf_counter()
    model = factories[task['id']](seed).fit(features, labels)
    elapsed = time.perf_counter() - started
    outcome = {'task_id': task['id'], 'status': 'success', 'seconds': elapsed}
    if task.get('check_scores'):
        outcome['training_probe_scores'] = model.predict_proba(features.iloc[::max(1, len(features) // 256)])[:, 1].tolist()
    return outcome


def unfinished(task, code):
    return {'task_id': task['id'], 'status': 'failure', 'error': code, 'seconds': None}


def observe_memory(stop, evidence):
    try:
        import psutil
    except ImportError:
        return
    parent = psutil.Process(os.getpid())
    evidence['system_total_bytes'] = psutil.virtual_memory().total
    while not stop.is_set():
        total = private = 0
        any_private = False
        for process in [parent, *parent.children(recursive=True)]:
            try:
                info = process.memory_info()
                total += info.rss
                if hasattr(info, 'private'):
                    any_private = True
                    private += info.private
            except psutil.Error:
                continue
        available = psutil.virtual_memory().available
        evidence['sampled_tree_rss_max_bytes'] = max(total, evidence.get('sampled_tree_rss_max_bytes', 0))
        if any_private:
            evidence['sampled_tree_private_max_bytes'] = max(private, evidence.get('sampled_tree_private_max_bytes', 0))
        evidence['sampled_available_min_bytes'] = min(available, evidence.get('sampled_available_min_bytes', available))
        stop.wait(.2)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data-dir', type=Path, required=True)
    parser.add_argument('--reference-dir', type=Path, required=True)
    parser.add_argument('--output-dir', type=Path, required=True)
    parser.add_argument('--evaluation-config', type=Path, default=Path('config/model_evaluation.json'))
    parser.add_argument('--workers', type=int, nargs='+', choices=(1, 2, 4), default=[1, 2, 4])
    parser.add_argument('--compare-budgets', action='store_true',
                        help='Measure uniform four-worker and capped two/four-worker policies')
    args = parser.parse_args()

    config = json.loads(args.evaluation_config.read_text(encoding='utf-8'))
    if config.get('status') != 'approved':
        parser.error('Approved configuration required')
    code = _timing_metadata(Path('config/model_tasks.yaml'), None)
    args.output_dir.mkdir(parents=True, exist_ok=False)
    started = time.perf_counter()
    frame, = load_partitions(args.data_dir, args.reference_dir, config, ('base_train_v1',))
    template = (build_features(frame), frame['is_fraud'].to_numpy(copy=True), config['seed'])
    del frame
    cases = [{'id': name} for name in ('elan-v1', 'elan-v2', 'titus-v1', 'titus-v2')]
    report = {'measurement': 'approved training full-partition refits only',
              'training_rows': len(template[0]), 'selection_rows': 0, 'folds_run': 0, 'seed': config['seed'],
              'dataset_version': config['dataset_version'], 'reference_sha256': config['reference_sha256'],
              'train_reference_sha256': config['reference_files']['candidate_base_train_v1.csv'],
              'input_seconds': time.perf_counter() - started, 'provenance': code, 'runs': []}
    variants = [('default', workers) for workers in args.workers]
    if args.compare_budgets:
        variants = [('uniform', 4), ('titus-capped', 2), ('titus-capped', 4)]
    for policy, workers in variants:
        active_cases = [dict(case, check_scores=True) for case in cases] if args.compare_budgets else cases
        if policy == 'titus-capped':
            for case in active_cases:
                if case['id'].startswith('titus-'):
                    case['native_threads'] = 1
                if case['id'] == 'titus-v2':
                    case['dispatch_priority'] = 1
        results = {}
        memory = {}
        stop = Event()
        observer = Thread(target=observe_memory, args=(stop, memory))
        observer.start()
        tick = time.perf_counter()
        try:
            execution = _execute_tasks(active_cases, template, args.output_dir, workers, refit,
                                       lambda result: results.update({result['task_id']: result}), unfinished)
        finally:
            stop.set()
            observer.join()
        run = {'policy': policy, 'wall_seconds': time.perf_counter() - tick, 'execution': execution,
               'memory': memory or None, 'tasks': [results[case['id']] for case in cases]}
        report['runs'].append(run)
        (args.output_dir / 'summary.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
        visible_tasks = [{key: value for key, value in task.items() if key != 'training_probe_scores'}
                         for task in run['tasks']]
        print(json.dumps({**run, 'tasks': visible_tasks}), flush=True)
    return int(any(task['status'] != 'success' for run in report['runs'] for task in run['tasks']))


if __name__ == '__main__':
    raise SystemExit(main())

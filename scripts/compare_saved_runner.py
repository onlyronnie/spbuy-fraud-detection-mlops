"""Compare trusted local runner receipts without fitting or predicting again."""

import argparse
import hashlib
import json
import math
from pathlib import Path


ABS_TOLERANCE = 1e-9  # Compared BLAS paths can differ at the last few decimal places.
COUNTS = {'true_positives', 'false_positives', 'true_negatives', 'false_negatives'}
FLOAT_METRICS = {'precision', 'recall', 'f1', 'pr_auc', 'flagged_rate'}


def read_json(path):
    return json.loads(path.read_text(encoding='utf-8'))


def sha256(path):
    with path.open('rb') as handle:
        return hashlib.file_digest(handle, 'sha256').hexdigest()


def require(condition, message):
    if not condition:
        raise ValueError(message)


def metric_delta(before, after):
    require(set(before) == set(after) and COUNTS <= set(before), 'Metric schema mismatch')
    changes = {}
    for key, old in before.items():
        new = after[key]
        if key in FLOAT_METRICS:
            require(all(type(v) in (int, float) and math.isfinite(v) for v in (old, new)),
                    f'Invalid floating metric: {key}')
            difference = abs(old - new)
            require(difference <= ABS_TOLERANCE, f'Floating metric differs: {key}')
            if difference:
                changes[key] = difference
        else:
            require(type(old) is type(new) and old == new
                    and (key not in COUNTS or type(old) is int), f'Exact metric differs: {key}')
    return changes


def verified_tasks(root, summary, measurement):
    require(summary['status'] == 'success' and summary['demonstration'] is False, 'Real successful run required')
    require(summary['dataset_version'] == measurement['dataset_version']
            and summary['selection_reference'] == measurement['selection_reference']
            and summary['reference_sha256'] == measurement['reference_sha256'], 'Run/measurement identity differs')
    tasks = summary['tasks']
    require([t['task_id'] for t in tasks] == [t['task'] for t in measurement['tasks']],
            'Task/measurement roster differs')
    require(len(set(t['task_id'] for t in tasks)) == len(tasks), 'Duplicate task')
    for task, measured in zip(tasks, measurement['tasks'], strict=True):
        result = task['result']
        require(task['mandatory'] is True and result['status'] == 'success'
                and result['demonstration'] is False and result['dataset_version'] == summary['dataset_version']
                and result['model_version'] == measured['model_version']
                and task['entrypoint'] == measured['entrypoint']
                and task['seconds'] == measured['seconds'], 'Task identity differs')
        require(read_json(root/'models'/f"{task['task_id']}.json") == task, 'Individual task receipt differs')
        artifact = Path(result['artifact']['path']).resolve()
        require((root/'models'/task['task_id']).resolve() in artifact.parents
                and sha256(artifact) == result['artifact']['sha256'] == measured['verification']['hash'],
                'Artifact path or checksum differs')
        require(sum(result['metrics'][k] for k in COUNTS) == measurement['partitions']['selection'],
                'Selection population differs')
    return tasks


def compare_roots(baseline, candidate):
    measurements = [read_json(root/'measurement.json') for root in (baseline, candidate)]
    reports = [read_json(root/'models'/'summary.json') for root in (baseline, candidate)]
    before, after = measurements
    for key in ('dataset_version', 'reference_sha256', 'selection_reference', 'references',
                'seed', 'cv_folds', 'partitions', 'config_sha256'):
        require(before[key] == after[key], f'Exact identity differs: {key}')
    require(reports[0]['protocol_version'] == reports[1]['protocol_version'], 'Protocol differs')
    original, updated = [verified_tasks(root, summary, measurement)
                         for root, summary, measurement in zip((baseline, candidate), reports, measurements, strict=True)]
    outcomes = []
    for old, new, receipt in zip(original, updated, after['tasks'], strict=True):
        for key in ('task_id', 'entrypoint'):
            require(old[key] == new[key], f'Task identity differs: {key}')
        for key in ('student_id', 'model_version', 'dataset_version'):
            require(old['result'][key] == new['result'][key], f'Model identity differs: {key}')
        probe = receipt['verification']['baseline_parity']
        require(probe['probe_flags_equal'] is True, 'Saved probe flags differ')
        for key in ('max_absolute_score_delta', 'absolute_threshold_delta'):
            require(0 <= probe[key] <= ABS_TOLERANCE, f'Probe tolerance failed: {key}')
        changes = metric_delta(old['result']['metrics'], new['result']['metrics'])
        outcomes.append({'task': new['task_id'], 'metric_deltas': changes,
                         'saved_probe_flags_equal': True, 'artifact_hashes_verified': True})
    return {'status': 'success', 'absolute_tolerance': ABS_TOLERANCE,
            'scope': 'saved aggregate metrics, checksums and saved synthetic-probe comparisons',
            'tasks': outcomes}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('baseline', type=Path)
    parser.add_argument('candidate', type=Path)
    args = parser.parse_args()
    try:
        print(json.dumps(compare_roots(args.baseline, args.candidate), indent=2))
    except (ValueError, KeyError, OSError) as error:
        parser.exit(1, f'Parity check failed: {error}\n')


if __name__ == '__main__':
    main()

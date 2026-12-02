"""PBI-39: replay measured ETL stage, training and logging times under other schedules.

Reads a saved ETL rehearsal receipt (for example
docs/evidence/fresh_inner_budget_rehearsal.json from #361) and estimates the
command-to-artifact time if the same measured task and logging durations were
scheduled differently. It trains nothing and contacts no service. The results
are estimates from one run, not measurements.

Usage:
    python -m scripts.replay_etl_schedule <receipt.json> [--read-seconds 45] [--titus-v2-seconds 60]
"""
import argparse
import json
import math
from pathlib import Path

PRE_STAGES = ('download', 'validate', 'clean', 'join', 'load')
STAGES = (*PRE_STAGES, 'cumulative', 'training', 'logging')
BASELINE_TASKS = {f'{owner}-{stage}' for owner in ('elan', 'shajesh', 'titus', 'veron')
                  for stage in ('v1', 'v2')}


def measured_seconds(value):
    if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
        raise ValueError('Receipt durations must be finite, nonnegative numbers')
    return value


def task_times(records, field):
    times = {record['task_id']: measured_seconds(record[field]) for record in records}
    if len(times) != len(records) or not BASELINE_TASKS <= times.keys():
        raise ValueError('Receipt must contain unique outcomes for every baseline model task')
    return times


def load_receipt(path):
    data = json.loads(Path(path).read_text(encoding='utf-8'))
    try:
        invocation = data['invocation']
        if (data['status'] != 'success' or invocation['exit_code'] != 0
                or data['data_committed'] is not True or data['post_load_state'] != 'done'):
            raise ValueError('Receipt must record a successful full ETL run')
        stages = data['stages']
        if ([stage['stage'] for stage in stages] != list(STAGES)
                or any(stage['status'] != 'success' for stage in stages)):
            raise ValueError('Receipt must contain all successful ETL stages in order')
        times = {stage['stage']: measured_seconds(stage['seconds']) for stage in stages}

        training = stages[6]['detail']
        tasks = training['tasks'] if 'tasks' in training else data['training']['tasks']
        published = stages[7]['detail'].get('models', data.get('models'))
        if any(task['status'] != 'success' for task in tasks):
            raise ValueError('Receipt contains an unsuccessful model fit')
        if any(model['training_status'] != 'success' or model['logging_status'] != 'success'
               or not model['run_id'] or not model['model_uri'] for model in published):
            raise ValueError('Receipt contains an unsuccessful or unverified model publication')
        train = task_times(tasks, 'seconds')
        logging = task_times(published, 'logging_seconds')
        if set(train) != set(logging):
            raise ValueError('Training and logging tasks differ in the receipt')
        return {'pre': sum(times[stage] for stage in PRE_STAGES), 'read': times['cumulative'],
                'partition': measured_seconds(training['partition_seconds']), 'train': train,
                'log': logging, 'measured_total': measured_seconds(invocation['command_to_artifact_seconds'])}
    except (KeyError, TypeError) as error:
        raise ValueError('Incomplete ETL rehearsal receipt') from error


def schedule(train, log, workers, log_threads, overlap):
    """Longest task first on `workers`; log on `log_threads`, either after all training or as each fit ends."""
    free, finished = [0.0] * workers, {}
    for task in sorted(train, key=lambda k: -train[k]):
        i = min(range(workers), key=free.__getitem__)
        free[i] += train[task]
        finished[task] = free[i]
    training_end = max(finished.values())
    threads, end = [0.0] * log_threads, training_end
    for task in sorted(finished, key=finished.get):
        i = min(range(log_threads), key=threads.__getitem__)
        threads[i] = max(threads[i], finished[task] if overlap else training_end) + log[task]
        end = max(end, threads[i])
    return training_end, end


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('receipt', type=Path)
    parser.add_argument('--read-seconds', type=float, help='what-if cumulative read time')
    parser.add_argument('--titus-v2-seconds', type=float, help='what-if Titus V2 fit time')
    args = parser.parse_args()
    try:
        r = load_receipt(args.receipt)
        for override in (args.read_seconds, args.titus_v2_seconds):
            if override is not None:
                measured_seconds(override)
    except (OSError, ValueError) as error:
        parser.error(str(error))
    read = args.read_seconds if args.read_seconds is not None else r['read']
    fixed = r['pre'] + read + r['partition']
    print(f"Measured receipt total {r['measured_total']:.1f} s. Modeled before training: {r['pre']:.1f} s stages + "
          f"{read:.1f} s read + {r['partition']:.1f} s partition = {fixed:.1f} s")
    titus = dict(r['train'])
    if args.titus_v2_seconds is not None:
        titus['titus-v2'] = args.titus_v2_seconds
    cases = [('Simulated baseline: 2 workers, serial publication', r['train'], 2, 1, False),
             ('Log each model as soon as it finishes', r['train'], 2, 1, True),
             ('Unconstrained scenario: 4 publishers', r['train'], 2, 4, True),
             ('Unconstrained scenario: 4 publishers + Titus V2 what-if', titus, 2, 4, True),
             ('Unconstrained scenario: 3 workers + 4 publishers', titus, 3, 4, True)]
    print("Simulated longest-first schedules. CPU, memory and publication contention are not modeled.")
    print(f"{'Schedule':58s} {'Training':>9s} {'+Logging':>9s} {'Total':>8s} {'vs 180 s':>9s}")
    for name, train, workers, threads, overlap in cases:
        training_end, end = schedule(train, r['log'], workers, threads, overlap)
        total = fixed + end
        print(f"{name:58s} {training_end:9.1f} {end:9.1f} {total:8.1f} {total - 180:+9.1f}")


if __name__ == '__main__':
    main()

"""Post-commit retraining gate for #228; no load, partition decision or model is invented."""

from pathlib import Path

REQUIRED_STAGES = ('validate', 'clean', 'join', 'load')


def retrain_after_load(stage_states, load_receipt, batch_id, manifest,
                       request_factory, run_tasks, output_dir):
    """Attempt models only after this execution's successful committed batch.

    request_factory supplies the PBI-18/32-resolved TrainingRequest and remains
    responsible for frozen membership, customer exclusions and refresh checks.
    run_tasks is the shared manifest runner. Neither callback runs on a failed
    prerequisite, including when this helper is called outside the main ETL.
    """
    stage_states = stage_states if isinstance(stage_states, dict) else {}
    load_receipt = load_receipt if isinstance(load_receipt, dict) else {}
    failed = [stage for stage in REQUIRED_STAGES if stage_states.get(stage) != 'success']
    if (failed or load_receipt.get('committed') is not True
            or load_receipt.get('batch_id') != batch_id):
        return {'status': 'skipped', 'reason': 'UPSTREAM_NOT_COMMITTED',
                'failed_stages': failed,
                'tasks': [{'task_id': task['id'], 'mandatory': task['mandatory'],
                           'status': 'skipped', 'reason': 'UPSTREAM_NOT_COMMITTED'}
                          for task in manifest['tasks']]}
    request = request_factory()
    return run_tasks(manifest, request, Path(output_dir))

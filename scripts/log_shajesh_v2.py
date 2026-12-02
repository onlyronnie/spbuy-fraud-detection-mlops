"""Publish the saved approved-base V2 result without fitting or scoring again."""

import argparse
import json
from pathlib import Path

from src.ml.models.shajesh_v2 import MODEL_VERSION
from src.ml.tracking import TrackingError, log_model


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--result', required=True, type=Path)
    args = parser.parse_args()
    result = json.loads(args.result.read_text(encoding='utf-8'))
    if (result.get('model_version') != MODEL_VERSION or result.get('student_id') != 'shajesh'
            or result.get('status') != 'success' or result.get('demonstration') is not False
            or result.get('data_kind') != 'approved_base' or result.get('evaluation_performed') is not True):
        parser.error('A saved official Shajesh V2 base evaluation is required')
    result['artifact']['path'] = str(args.result.with_name('pipeline.joblib'))
    context = {key: result[key] for key in ('seconds', 'protocol_version', 'reference_sha256',
               'selection_reference', 'reference_dataset_version', 'source_commit')}
    context.update(batch_id='base', task_id='shajesh-v2', purpose='graded-v2',
                   execution_id='shajesh-v2-official-' + result['artifact']['sha256'][:16])
    try:
        receipt = log_model(result, context)
    except TrackingError as error:
        parser.exit(1, f'{error}\n')
    args.result.with_name('mlflow_run.json').write_text(
        json.dumps(receipt, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(receipt, indent=2))


if __name__ == '__main__':
    main()

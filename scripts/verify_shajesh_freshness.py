"""Verify retained Shajesh Prefect freshness evidence without contacting RDS."""

import argparse
from decimal import Decimal
import csv
import hashlib
import json
from pathlib import Path
import tempfile
from uuid import UUID

import pandas as pd

from src.analytics.shajesh.analysis import COUNTS, DIMENSIONS, write_analysis


def verify(root, delta_orders, delta_fraud):
    before, after = json.loads((root / 'receipt.json').read_text(encoding='utf-8'))['runs']
    if ([r['state'] for r in (before, after)] != ['Completed', 'Completed']
            or before['id'] == after['id'] or before['deployment_id'] != after['deployment_id']
            or before['output']['database'] != after['output']['database']):
        raise ValueError('Expected distinct completed runs of the same isolated deployment')
    observed = tuple(after['output'][k] - before['output'][k] for k in ('orders', 'fraud'))
    if observed != (delta_orders, delta_fraud):
        raise ValueError('Unexpected source delta')

    result = {'run_ids': [before['id'], after['id']], 'deployment_id': before['deployment_id'],
              'source_deltas': dict(zip(('orders', 'fraud'), observed, strict=True)), 'analyses': {}}
    for name, dimensions in DIMENSIONS.items():
        evidence = []
        for run in (before, after):
            directory = root / 'runs' / str(UUID(run['id']))
            source = json.loads((directory / 'receipt.json').read_text(encoding='utf-8'))
            if source != run['output']:
                raise ValueError('The on-disk source receipt differs from the API receipt')
            table, chart = (directory / f'{name}.{suffix}' for suffix in ('csv', 'png'))
            with table.open(newline='', encoding='utf-8') as handle:
                rows = list(csv.DictReader(handle))
            totals = {key: int(sum(Decimal(row[key]) for row in rows)) for key in COUNTS}
            if totals != {key: source[key] for key in COUNTS}:
                raise ValueError('Table counts differ from the source receipt')
            keys = [tuple(row[key] for key in dimensions) for row in rows]
            if len(set(keys)) != len(rows):
                raise ValueError('Repeated analysis group')
            for row in rows:
                orders, fraud, invalid = (Decimal(row[key]) for key in COUNTS)
                eligible = orders - invalid
                if (any(value != value.to_integral_value() for value in (orders, fraud, invalid))
                        or min(orders, fraud, invalid, eligible) < 0 or fraud > eligible
                        or row['sparse'] not in ('True', 'False')
                        or (row['sparse'] == 'True') != (orders < 100)
                        or (eligible and abs(Decimal(row['fraud_rate']) - fraud / eligible) > Decimal('1e-12'))
                        or (not eligible and row['fraud_rate'])):
                    raise ValueError('Group counts, sparse flag or rate disagree')
            if not chart.read_bytes().startswith(b'\x89PNG\r\n\x1a\n'):
                raise ValueError('Expected retained PNG')
            with tempfile.TemporaryDirectory() as output:
                frame = pd.read_csv(table, dtype={key: str for key in dimensions})
                regenerated = write_analysis(frame, source, output, name)
            evidence.append({'run_id': run['id'], 'totals': totals,
                             'saved_table_sha256': hashlib.sha256(table.read_bytes()).hexdigest(),
                             'saved_chart_sha256': hashlib.sha256(chart.read_bytes()).hexdigest(),
                             'render_from_saved_table_sha256': regenerated['chart_sha256']})
        if evidence[0]['saved_table_sha256'] == evidence[1]['saved_table_sha256']:
            raise ValueError('Expected aggregate table to reflect source change')
        result['analyses'][name] = evidence
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root', type=Path)
    parser.add_argument('--delta-orders', required=True, type=int)
    parser.add_argument('--delta-fraud', required=True, type=int)
    args = parser.parse_args()
    print(json.dumps(verify(args.root, args.delta_orders, args.delta_fraud), indent=2))

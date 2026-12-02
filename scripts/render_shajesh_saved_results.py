"""Verify saved aggregate outputs and redraw them without querying RDS."""

import argparse
import hashlib
import json
from pathlib import Path
from time import perf_counter

import pandas as pd

from src.analytics.shajesh.analysis import COUNTS, DIMENSIONS, draw_analysis, summarise, write_analysis


DEFAULT_SOURCE = Path('docs/evidence/shajesh_analytics/tables')
DEFAULT_RECEIPT = Path('docs/evidence/shajesh_analytics/source_flow_receipt.json')
DEFAULT_FLOW_RUN_ID = 'fb5bfad1-7884-492d-ba2f-e363bd217a2b'


def verify_source(source, expected_hash, name):
    raw = source.read_bytes()
    raw_hash = hashlib.sha256(raw).hexdigest()
    if raw_hash == expected_hash:
        return raw_hash
    # Git may translate the original CSV record endings on checkout.
    lf = raw.replace(b'\r\n', b'\n')
    if any(hashlib.sha256(candidate).hexdigest() == expected_hash
           for candidate in (lf, lf.replace(b'\n', b'\r\n'))):
        return raw_hash
    raise ValueError(f'Saved aggregate checksum mismatch: {name}')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source-dir', type=Path,
                        default=DEFAULT_SOURCE)
    parser.add_argument('--receipt', type=Path,
                        default=DEFAULT_RECEIPT)
    parser.add_argument('--output-dir', type=Path,
                        default=Path('artifacts/analytics/shajesh-saved-preview'))
    args = parser.parse_args()
    receipt_bytes = args.receipt.read_bytes()
    receipt = json.loads(receipt_bytes)
    bundled = (args.source_dir.resolve() == DEFAULT_SOURCE.resolve()
               and args.receipt.resolve() == DEFAULT_RECEIPT.resolve())
    expected = {row['analysis']: row for row in receipt['analyses']}
    args.output_dir.mkdir(parents=True, exist_ok=False)
    started, outputs, sources, details = perf_counter(), [], {}, {}
    for name, dimensions in DIMENSIONS.items():
        source = args.source_dir / f'{name}.csv'
        digest = verify_source(source, expected[name]['table_sha256'], name)
        table = pd.read_csv(source, keep_default_na=False)
        if table.duplicated(dimensions).any():
            raise ValueError(f'Duplicate aggregate group: {name}')
        if any(int(table[key].sum()) != receipt[key] for key in COUNTS):
            raise ValueError(f'Original flow population mismatch: {name}')
        outputs.append(write_analysis(table, receipt, args.output_dir, name))
        sources[name] = digest
        if name == 'association-value' and table.country.eq('PK').any():
            detail = args.output_dir / 'association-value-PK.png'
            grouped = summarise(table, dimensions)
            draw_analysis(grouped.loc[grouped.country.eq('PK')], receipt, detail, name)
            details[detail.name] = hashlib.sha256(detail.read_bytes()).hexdigest()
    result = {'mode': 'offline redraw of saved Prefect aggregate outputs',
              'source_flow_run_id': DEFAULT_FLOW_RUN_ID if bundled else None,
              'source_receipt_sha256': hashlib.sha256(receipt_bytes).hexdigest(),
              'source_table_sha256': sources,
              'receipt_table_sha256': {name: expected[name]['table_sha256'] for name in sources},
              'detail_chart_sha256': details,
              'fresh_rds_query': False,
              'seconds': round(perf_counter() - started, 3), 'analyses': outputs}
    (args.output_dir / 'render_receipt.json').write_text(
        json.dumps(result, indent=2, allow_nan=False), encoding='utf-8')
    print(json.dumps(result, allow_nan=False))


if __name__ == '__main__':
    main()

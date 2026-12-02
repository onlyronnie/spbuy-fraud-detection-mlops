"""Reproduce offline base membership/baseline evidence without model fitting or final-test reads."""

import argparse
import hashlib
import json
from pathlib import Path
import time

from src.data.clean import clean_batch, load_batch
from src.data.join import join_labelled_orders
from src.ml.cumulative_partitions import partition_cumulative
from src.ml.features import CATEGORICAL_FEATURE_COLUMNS, FEATURE_COLUMNS


def verify(data_dir, reference_dir, config):
    def hashes():
        for name, expected in config['source_sha256'].items():
            with (data_dir / f'{name}_base.csv').open('rb') as handle:
                if hashlib.file_digest(handle, 'sha256').hexdigest() != expected:
                    raise ValueError('Base source hash changed')
    hashes()
    tick = time.perf_counter()
    cleaned = clean_batch(load_batch(data_dir, 'base'))
    clean_seconds = time.perf_counter() - tick
    tick = time.perf_counter()
    joined = join_labelled_orders(cleaned.customers, cleaned.orders, cleaned.labels).data
    join_seconds = time.perf_counter() - tick
    tick = time.perf_counter()
    train, _, report = partition_cumulative(joined, config, reference_dir)
    partition_seconds = time.perf_counter() - tick
    hashes()
    baseline = {'feature_columns': list(FEATURE_COLUMNS),
        'training_fraud_rate': float(train.is_fraud.mean()),
        'categories': {c: sorted(train[c].astype('string').fillna('<missing>').unique().tolist())
                       for c in CATEGORICAL_FEATURE_COLUMNS}}
    return {'scope': 'offline base membership/training-only baseline; not cumulative RDS or reuse approval',
            'reference_sha256': config['reference_sha256'], 'source_sha256_before_after_match': True,
            'counts': report, 'baseline': baseline, 'timings_seconds': {
                'local_source_load_and_clean': clean_seconds, 'local_join': join_seconds,
                'partition_resolution': partition_seconds},
            'final_test_reference_opened': False, 'model_training_performed': False,
            'validation_reuse_ledger_verified': False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data-dir', type=Path, required=True)
    parser.add_argument('--reference-dir', type=Path, required=True)
    parser.add_argument('--evaluation-config', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        parser.error('Use a new evidence path; do not overwrite previous measurements')
    config = json.loads(args.evaluation_config.read_text(encoding='utf-8'))
    evidence = verify(args.data_dir, args.reference_dir, config)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open('x', encoding='utf-8') as handle:
        json.dump(evidence, handle, indent=2, allow_nan=False)
    print(json.dumps(evidence, indent=2, allow_nan=False))


if __name__ == '__main__':
    main()

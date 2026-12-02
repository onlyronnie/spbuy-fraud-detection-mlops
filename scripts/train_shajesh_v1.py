"""Run Shajesh V1 from accepted source/reference identities; no final-test reads."""

import argparse
import hashlib
import json
from pathlib import Path
import sys

import pandas as pd

from src.data.clean import clean_batch, load_batch
from src.data.join import join_labelled_orders
from src.ml.models.shajesh_v1 import train
from src.ml.training_contract import TrainingRequest


def checked_hash(path, expected):
    with path.open('rb') as source:
        actual = hashlib.file_digest(source, 'sha256').hexdigest()
    if actual != expected:
        raise ValueError(f'Input SHA-256 mismatch: {path.name}')


def load_partitions(data_dir, reference_dir, config,
                    references=('base_train_v1', 'base_selection_val_v1')):
    if any(reference not in ('base_train_v1', 'base_selection_val_v1') for reference in references):
        raise ValueError('Only the approved training and selection references are supported')
    if config.get('status') != 'approved' or not config.get('dataset_version'):
        raise ValueError('Accepted evaluation configuration required')
    for name, digest in config['source_sha256'].items():
        checked_hash(data_dir / f'{name}_base.csv', digest)
    cleaned = clean_batch(load_batch(data_dir, 'base'))
    joined = join_labelled_orders(cleaned.customers, cleaned.orders, cleaned.labels).data
    print(f'Cleaned and joined {len(joined)} source orders', file=sys.stderr, flush=True)
    frames = []
    for reference in references:
        filename = f'candidate_{reference}.csv'
        checked_hash(reference_dir / filename, config['reference_files'][filename])
        keys = pd.read_csv(reference_dir / filename, dtype='string', keep_default_na=False)
        if not keys['split'].eq(reference).all() or keys.duplicated(['country_code','order_id']).any():
            raise ValueError('Reference membership invalid')
        frame = keys[['country_code','order_id','customer_id']].merge(
            joined, on=['country_code','order_id','customer_id'], how='left', validate='one_to_one')
        if len(frame) != len(keys) or frame.is_fraud.isna().any():
            raise ValueError('Reference rows missing from verified joined source')
        frames.append(frame)
    # Reading/hash checking the raw sources does not inspect final-test examples or performance.
    # The final-test reference file is never opened by this training entry point.
    for name, digest in config['source_sha256'].items():
        checked_hash(data_dir / f'{name}_base.csv', digest)
    return frames


def build_request(data_dir, reference_dir, config, artifact_dir):
    frames = load_partitions(data_dir, reference_dir, config)
    return TrainingRequest('shajesh', 'shajesh-tree-v1', *frames, config,
                           config['seed'], config['dataset_version'], artifact_dir,
                           demonstration=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data-dir', type=Path, required=True)
    parser.add_argument('--reference-dir', type=Path, required=True)
    parser.add_argument('--evaluation-config', type=Path, required=True)
    parser.add_argument('--artifact-dir', type=Path, required=True)
    args = parser.parse_args()
    config = json.loads(args.evaluation_config.read_text(encoding='utf-8'))
    request = build_request(args.data_dir, args.reference_dir, config, args.artifact_dir)
    print(f'Training {len(request.train)} rows; selection {len(request.selection)} rows', file=sys.stderr, flush=True)
    result = train(request)
    print(json.dumps(result, indent=2, allow_nan=False))
    return 0 if result['status'] == 'success' else 1


if __name__ == '__main__':
    raise SystemExit(main())

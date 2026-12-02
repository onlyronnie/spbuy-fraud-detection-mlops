"""Profile Shajesh V2 training folds or run a separately authorized evaluation."""

import argparse
from dataclasses import replace
import hashlib
import json
import os
from pathlib import Path
import platform
import subprocess
import time

import joblib
import numpy as np
import pandas as pd
import sklearn

from scripts.train_shajesh_v1 import build_request, load_partitions
from src.ml.models.shajesh_v2 import MODEL_VERSION, baseline_decision, fit_training, train


ROOT = Path(__file__).resolve().parents[1]


def synthetic_training(seed=42, rows=4096):
    """Deterministic synthetic fold workload. No assessment rows or credentials."""
    rng = np.random.default_rng(seed)
    country = rng.choice(['MY', 'PH', 'BD', 'PK'], rows)
    payment = rng.choice(['cash', 'card', 'wallet'], rows)
    value = rng.gamma(3, 20, rows)
    fraud = rng.random(rows) < (.08 + .20 * (value > 75) + .16 * (payment == 'cash'))
    value[::23] = np.nan
    return pd.DataFrame({'country_code': country, 'payment_method': payment,
                         'collect_type': rng.choice(['delivery', 'pickup'], rows),
                         'order_value': value, 'num_items_ordered': rng.integers(1, 7, rows),
                         'customer_id': np.arange(rows) // 2, 'is_fraud': fraud.astype(int)})


def provenance(config, config_bytes):
    def git(*args):
        return subprocess.check_output(['git', '-C', str(ROOT), *args], text=True).strip()

    return {'source_commit': git('rev-parse', 'HEAD'),
            'tracked_changes': bool(git('status', '--porcelain', '--untracked-files=no')),
            'evaluation_config_sha256': hashlib.sha256(config_bytes).hexdigest(),
            'protocol_version': config['protocol_version'], 'reference_sha256': config['reference_sha256'],
            'reference_dataset_version': config['dataset_version'],
            'environment': {'platform': platform.platform(), 'python': platform.python_version(),
                            'logical_cpus': os.cpu_count(), 'scikit_learn': sklearn.__version__,
                            'numpy': np.__version__, 'pandas': pd.__version__, 'joblib': joblib.__version__}}


def main(argv=None):
    started = time.perf_counter()
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument('--training-only', action='store_true', help='Read the approved training reference only')
    modes.add_argument('--synthetic-training-only', action='store_true')
    parser.add_argument('--data-dir', type=Path)
    parser.add_argument('--reference-dir', type=Path)
    parser.add_argument('--evaluation-config', type=Path, default=ROOT / 'config/model_evaluation.json')
    parser.add_argument('--artifact-dir', type=Path, required=True)
    args = parser.parse_args(argv)
    if args.artifact_dir.exists():
        parser.error('Use a new artifact directory')
    config_bytes = args.evaluation_config.read_bytes()
    config = json.loads(config_bytes)
    training_only = args.training_only or args.synthetic_training_only
    if not training_only and not baseline_decision(config):
        parser.error('Official evaluation requires a recorded #171 decision accepting #365 as Shajesh V1')
    if not args.synthetic_training_only and not (args.data_dir and args.reference_dir):
        parser.error('Approved source and reference directories are required')
    if training_only:
        if args.synthetic_training_only:
            frame = synthetic_training(config['seed'])
            identity = {'dataset_version': 'synthetic-shajesh-v2-fold-profile',
                        'fixture_sha256': hashlib.sha256(
                            pd.util.hash_pandas_object(frame).to_numpy().tobytes()).hexdigest()}
        else:
            frame, = load_partitions(args.data_dir, args.reference_dir, config, ('base_train_v1',))
            identity = {'dataset_version': config['dataset_version'],
                        'train_reference_sha256': config['reference_files']['candidate_base_train_v1.csv'],
                        'source_sha256': config['source_sha256']}
        input_seconds = round(time.perf_counter() - started, 6)
        model, report = fit_training(frame, config['seed'], config['cv_folds'], config['minimum_recall'])
        args.artifact_dir.mkdir(parents=True, exist_ok=False)
        artifact = args.artifact_dir / 'pipeline.joblib'
        joblib.dump(model, artifact)
        with artifact.open('rb') as handle:
            report['artifact'] = {'path': str(artifact), 'sha256': hashlib.file_digest(handle, 'sha256').hexdigest()}
        report.update(identity, status='training_only', evaluation_performed=False,
                      data_kind='synthetic' if args.synthetic_training_only else 'approved_training_reference',
                      baseline_status='provisional' if not baseline_decision(config) else 'recorded')
    else:
        request = build_request(args.data_dir, args.reference_dir, config, args.artifact_dir)
        input_seconds = round(time.perf_counter() - started, 6)
        report = train(replace(request, model_version=MODEL_VERSION))
        if report['status'] != 'success':
            print(json.dumps(report, indent=2, allow_nan=False))
            return 1
        report.update(evaluation_performed=True, data_kind='approved_base',
                      source_sha256=config['source_sha256'],
                      train_reference_sha256=config['reference_files']['candidate_base_train_v1.csv'],
                      selection_reference_sha256=config['reference_files']['candidate_base_selection_val_v1.csv'])
    report.update(provenance(config, config_bytes), student_id='shajesh', model_version=MODEL_VERSION,
                  input_seconds=input_seconds, wall_seconds=round(time.perf_counter() - started, 6))
    (args.artifact_dir / 'result.json').write_text(json.dumps(report, indent=2, allow_nan=False),
                                                   encoding='utf-8')
    print(json.dumps(report, indent=2, allow_nan=False))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

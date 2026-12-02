"""Proposed v1 training boundary for #221; no final-test frame is accepted."""

from dataclasses import dataclass
from pathlib import Path
import math

import pandas as pd

from src.ml.features import SOURCE_COLUMNS

CONTRACT_VERSION = 'training-contract-v1-proposal'
METRICS = ('precision', 'recall', 'f1', 'false_positives', 'true_positives',
           'false_negatives', 'true_negatives')


class ContractError(ValueError):
    """Invalid metadata, partition identities or structured result."""


@dataclass
class TrainingRequest:
    student_id: str
    model_version: str
    train: pd.DataFrame
    selection: pd.DataFrame
    evaluation_config: dict
    seed: int
    dataset_version: str
    artifact_dir: Path
    demonstration: bool = False


def validate_request(request):
    if not isinstance(request.demonstration, bool) or not isinstance(request.evaluation_config, dict):
        raise ContractError('Boolean demonstration marker and evaluation configuration dict required')
    if not isinstance(request.artifact_dir, Path):
        raise ContractError('artifact_dir must be a Path')
    for value in (request.student_id, request.model_version, request.dataset_version):
        if not isinstance(value, str) or not value.strip():
            raise ContractError('Nonempty student/model/dataset identity required')
    if isinstance(request.seed, bool) or not isinstance(request.seed, int) or request.seed < 0:
        raise ContractError('Nonnegative integer seed required')
    config = request.evaluation_config
    if config.get('selection_reference') != 'base_selection_val_v1' and not request.demonstration:
        raise ContractError('Approved selection reference required')
    approvals = config.get('approval_links', {})
    if not request.demonstration:
        if (config.get('status') != 'approved' or not isinstance(approvals, dict)
                or set(approvals) != {'shajesh', 'veron', 'elan', 'titus'}
                or not all(isinstance(url, str) and url.startswith('https://github.com/')
                           for url in approvals.values())):
            raise ContractError('Four-person approved evaluation protocol required')
    floor = config.get('minimum_recall')
    if isinstance(floor, bool) or not isinstance(floor, (int, float)) or not 0 < floor <= 1:
        raise ContractError('Numeric minimum_recall in (0,1] required')
    required = set(SOURCE_COLUMNS) | {'country_code', 'order_id', 'customer_id', 'is_fraud'}
    identities = []
    customers = []
    for frame in (request.train, request.selection):
        if not isinstance(frame, pd.DataFrame) or not frame.columns.is_unique or not required.issubset(frame) or frame.empty:
            raise ContractError('Nonempty labelled frames with required columns needed')
        keys = frame[['country_code', 'order_id', 'customer_id']]
        if keys.isna().any().any() or any(keys[c].astype('string').str.strip().eq('').any() for c in keys):
            raise ContractError('Missing partition identity')
        if frame.duplicated(['country_code', 'order_id']).any():
            raise ContractError('Duplicate order identity')
        if frame.is_fraud.isna().any() or set(frame.is_fraud.unique()) != {0, 1}:
            raise ContractError('Each partition must contain binary labels and both classes')
        identities.append(set(frame[['country_code', 'order_id']].itertuples(index=False, name=None)))
        customers.append(set(frame[['country_code', 'customer_id']].itertuples(index=False, name=None)))
    if identities[0] & identities[1]:
        raise ContractError('Training and selection order IDs overlap')
    if config.get('group_by_customer', True) and customers[0] & customers[1]:
        raise ContractError('Training and selection customer groups overlap')


def failure_result(request, code):
    """Use stable public error codes; never serialize raw exceptions or rows."""
    return {'contract_version': CONTRACT_VERSION, 'student_id': request.student_id,
            'model_version': request.model_version, 'dataset_version': request.dataset_version,
            'status': 'failure', 'metrics': None, 'artifact': None,
            'error': {'code': code}, 'demonstration': request.demonstration}


def validate_result(result):
    required = {'contract_version', 'student_id', 'model_version', 'dataset_version',
                'status', 'metrics', 'artifact', 'error', 'demonstration'}
    if not required.issubset(result) or result['contract_version'] != CONTRACT_VERSION:
        raise ContractError('Missing fields or unsupported contract version')
    for name in ('student_id', 'model_version', 'dataset_version'):
        if not isinstance(result[name], str) or not result[name].strip():
            raise ContractError('Missing result identity')
    if not isinstance(result['demonstration'], bool):
        raise ContractError('Demonstration marker must be boolean')
    if result['status'] == 'failure':
        if not isinstance(result['error'], dict) or not result['error'].get('code'):
            raise ContractError('Structured failure code required')
        if result['metrics'] is not None or result['artifact'] is not None:
            raise ContractError('Failure must not advertise successful metrics/artifact')
        return
    if result['status'] != 'success' or result['error'] is not None:
        raise ContractError('Invalid success/failure state')
    metrics = result['metrics']
    if not isinstance(metrics, dict) or not set(METRICS).issubset(metrics):
        raise ContractError('Missing fraud metrics or confusion counts')
    for name in METRICS:
        value = metrics[name]
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
            raise ContractError('Metrics must be finite nonnegative numbers')
        if name in ('precision', 'recall', 'f1') and value > 1:
            raise ContractError('Fraud metric outside [0,1]')
        if name not in ('precision', 'recall', 'f1') and int(value) != value:
            raise ContractError('Confusion counts must be integers')
    artifact = result['artifact']
    if not isinstance(artifact, dict) or not artifact.get('path'):
        raise ContractError('Fitted artifact path and SHA-256 required')
    digest = artifact.get('sha256')
    if not isinstance(digest, str) or len(digest) != 64 or any(c not in '0123456789abcdef' for c in digest):
        raise ContractError('Fitted artifact SHA-256 must be 64 lowercase hexadecimal characters')

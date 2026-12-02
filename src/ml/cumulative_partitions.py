"""Resolve cumulative training plus the unchanged selection reference under PBI-18.

Final-test examples/reference files are never opened. Approval/reuse metadata
must come from the real team record; a fixture is not production approval.
"""

import hashlib
import io
from pathlib import Path

import pandas as pd

from src.ml.features import CATEGORICAL_FEATURE_COLUMNS, FEATURE_COLUMNS
from src.ml.training_contract import TrainingRequest, validate_request

KEY = ['country_code', 'order_id', 'customer_id']


def _reference(reference_dir, config, name):
    filename = f'candidate_{name}.csv'
    content = (Path(reference_dir) / filename).read_bytes()
    if hashlib.sha256(content).hexdigest() != config['reference_files'][filename]:
        raise ValueError('Frozen reference hash mismatch')
    frame = pd.read_csv(io.BytesIO(content), dtype='string', keep_default_na=False)
    if (set(frame.columns) != {*KEY, 'split'} or frame.empty
            or frame[KEY].isna().any().any()
            or any(frame[c].str.strip().eq('').any() for c in KEY)
            or frame.duplicated(['country_code', 'order_id']).any()
            or not frame.split.eq(name).all()):
        raise ValueError('Invalid frozen reference membership')
    return frame


def _membership(reference_dir, config):
    spec = config.get('frozen_customer_membership', {})
    if (spec.get('filename') != 'frozen_base_customers_v1.csv'
            or spec.get('base_reference_sha256') != config.get('reference_sha256')):
        raise ValueError('Hash-verified frozen base customer membership required')
    raw = (Path(reference_dir) / spec['filename']).read_bytes()
    if hashlib.sha256(raw).hexdigest() != spec.get('sha256'):
        raise ValueError('Frozen customer membership hash mismatch')
    groups = pd.read_csv(io.BytesIO(raw), dtype='string', keep_default_na=False)
    columns = ['country_code', 'customer_id', 'split']
    if (set(groups) != set(columns) or len(groups) != spec.get('customers')
            or groups.empty or groups.isna().any().any()
            or any(groups[c].str.strip().eq('').any() for c in columns)
            or groups.duplicated(columns[:2]).any()
            or set(groups.split) != {'base_train_v1', 'base_selection_val_v1', 'base_final_test_v1'}):
        raise ValueError('Invalid frozen customer membership')
    return groups


def validate_partition_context(config, reference_dir):
    """Validate approved frozen metadata before any ETL download/load side effect."""
    groups, _ = _validated_references(config, reference_dir)
    return groups


def _validated_references(config, reference_dir):
    if (config.get('status') != 'approved' or config.get('group_by_customer') is not True
            or config.get('selection_reference') != 'base_selection_val_v1'
            or not isinstance(config.get('protocol_version'), str) or not config['protocol_version']):
        raise ValueError('Versioned approved evaluation policy required')
    groups = _membership(reference_dir, config)
    references = {}
    for name in ['base_train_v1', 'base_selection_val_v1']:
        keys = _reference(reference_dir, config, name)
        mapped = keys.merge(groups, on=['country_code', 'customer_id'], how='left',
                            validate='many_to_one', suffixes=('', '_frozen'))
        if not mapped.split_frozen.eq(name).fillna(False).all():
            raise ValueError('Frozen order/customer membership disagrees')
        references[name] = keys
    return groups, references


def partition_cumulative(frame, config, reference_dir):
    """Use frozen base groups; every first-seen customer goes to training."""
    groups, references = _validated_references(config, reference_dir)
    if (not frame.columns.is_unique or not set(KEY).issubset(frame) or frame.empty
            or frame[KEY].isna().any().any()
            or any(frame[c].astype('string').str.strip().eq('').any() for c in KEY)
            or frame.duplicated(['country_code', 'order_id']).any()):
        raise ValueError('Valid unique cumulative identities required')
    identities = frame[KEY].astype('string')
    assignments = identities.merge(groups, on=['country_code', 'customer_id'],
                                   how='left', validate='many_to_one', sort=False)
    del identities, groups
    assignments['_position'] = range(len(assignments))
    for split, keys in references.items():
        present = keys[KEY].merge(assignments, on=KEY, how='left', validate='one_to_one')
        if not present.split.eq(split).fillna(False).all():
            raise ValueError('Cumulative data lost or changed a frozen reference identity')
        if split == 'base_selection_val_v1':
            selection_positions = present['_position'].to_numpy(dtype='intp', copy=True)
        del present
    eligible = assignments.split.isna() | assignments.split.eq('base_train_v1')
    columns = KEY + [column for column in frame if column not in KEY]

    def gather(rows):
        # The left join preserves frame order, while the frozen validation
        # join above retains selection reference order.
        return frame.iloc[rows][columns].astype(dict.fromkeys(KEY, 'string'))

    train = gather(eligible.to_numpy(dtype=bool))
    # The reader can return the same dataset in a different order. Stabilize
    # grouped folds and fit inputs without changing rows or selection order.
    train = train.sort_values(['country_code', 'order_id'], ignore_index=True)
    selection = gather(selection_positions).reset_index(drop=True)
    if selection.is_fraud.isna().any():
        raise ValueError('Frozen selection labels missing')
    report = {'cumulative_rows': len(frame), 'training_rows': len(train),
              'selection_rows': len(selection), 'excluded_from_fitting': len(frame) - len(train),
              'first_seen_customer_orders_in_training': int(assignments.split.isna().sum()),
              'new_validation_group_orders_not_scored': int(
                  assignments.split.eq('base_selection_val_v1').sum()) - len(selection),
              'final_test_reference_opened': False}
    return train, selection, report


def check_reuse_state(train, config):
    """Report promotion review gates; automatic retraining does not consume a round."""
    state = config.get('validation_reuse_state')
    blocked = lambda code: {'promotion_allowed': False, 'triggers': [code],
                            'selection_round': None, 'round_incremented': False}
    if not isinstance(state, dict):
        return blocked('SELECTION_HISTORY_UNVERIFIED')
    if (state.get('reference_sha256') != config.get('reference_sha256')
            or type(state.get('selection_round')) is not int or state['selection_round'] < 1):
        return blocked('INVALID_SELECTION_HISTORY')
    baseline = state.get('baseline')
    if not isinstance(baseline, dict):
        return blocked('BASELINE_UNVERIFIED')
    rate = baseline.get('training_fraud_rate')
    known = baseline.get('categories')
    if (isinstance(rate, bool) or not isinstance(rate, (int, float)) or not 0 <= rate <= 1
            or not isinstance(known, dict) or set(known) != set(CATEGORICAL_FEATURE_COLUMNS)
            or any(not isinstance(known[c], list) or not all(isinstance(v, str) for v in known[c])
                   for c in CATEGORICAL_FEATURE_COLUMNS)):
        return blocked('BASELINE_UNVERIFIED')
    triggers = []
    if baseline.get('feature_columns') != list(FEATURE_COLUMNS):
        triggers.append('SCHEMA_REVIEW')
    if state['selection_round'] >= 5:
        triggers.append('VALIDATION_REUSE_LIMIT')
    if abs(float(train.is_fraud.mean()) - rate) > .05:
        triggers.append('FRAUD_RATE_SHIFT')
    unseen = {}
    for column in CATEGORICAL_FEATURE_COLUMNS:
        observed = train[column].astype('string').fillna('<missing>')
        unseen[column] = float((~observed.isin(known[column])).mean())
        if unseen[column] > .05:
            triggers.append(f'UNSEEN_CATEGORY_{column.upper()}')
    return {'promotion_allowed': not triggers, 'selection_round': state['selection_round'],
            'triggers': triggers, 'unseen_rates': unseen, 'round_incremented': False}


def prepare_request(cumulative, config, reference_dir, artifact_dir):
    """Adapter called after committed load + PBI-32 checks, before any learner fit."""
    frame, dataset_version, _ = cumulative
    train, selection, _ = partition_cumulative(frame, config, reference_dir)
    from copy import deepcopy
    config = deepcopy(config)
    config['promotion_gate'] = check_reuse_state(train, config)
    request = TrainingRequest('runner', 'manifest', train, selection, config, config['seed'],
                              dataset_version, Path(artifact_dir), demonstration=False)
    validate_request(request)
    return request

"""Candidate customer-disjoint split references; no model fitting or approval."""

import hashlib
import json

import pandas as pd

ORDER_KEY = ['country_code', 'order_id']
CUSTOMER_KEY = ['country_code', 'customer_id']
SPLITS = ('base_train_v1', 'base_selection_val_v1', 'base_final_test_v1')


def candidate_references(joined, seed=42):
    """Allocate whole customers by a versioned SHA-256 bucket (70/15/15).

    Ratios apply in expectation to customers, not exactly to order rows.
    Sorted string composite keys make assignment independent of input order
    and pandas indices. Labels and predictive values do not affect assignment.
    """
    required = list(dict.fromkeys(ORDER_KEY + CUSTOMER_KEY))
    if not joined.columns.is_unique or not set(required).issubset(joined):
        raise ValueError('Missing or duplicate identity columns')
    frame = joined[required].copy().astype('string')
    if frame.empty:
        raise ValueError('Expected nonempty one-row-per-order input')
    if frame.isna().any().any() or any(frame[c].str.strip().eq('').any() for c in required):
        raise ValueError('Missing composite identity')
    if frame.duplicated(ORDER_KEY).any():
        raise ValueError('Expected nonempty one-row-per-order input')
    if isinstance(seed, bool) or not isinstance(seed, int) or seed < 0:
        raise ValueError('Seed must be a nonnegative integer')

    def assign(customer):
        payload = json.dumps(['customer-sha256-v1', seed, *customer],
                             ensure_ascii=True, separators=(',', ':'))
        bucket = int(hashlib.sha256(payload.encode()).hexdigest()[:16], 16)
        if bucket < (7 * 2**64) // 10:
            return 'base_train_v1'
        if bucket < (85 * 2**64) // 100:
            return 'base_selection_val_v1'
        return 'base_final_test_v1'

    groups = frame[CUSTOMER_KEY].drop_duplicates()
    groups['split'] = [assign(row) for row in groups.itertuples(index=False, name=None)]
    result = frame.merge(groups, on=CUSTOMER_KEY, validate='many_to_one')
    result = result.sort_values(ORDER_KEY).reset_index(drop=True)
    if set(result.split) != set(SPLITS):
        raise ValueError('Too few customer groups for three nonempty splits')
    return result


def reference_digest(references):
    """Hash canonical exact identities and membership, with no labels."""
    content = references.sort_values(ORDER_KEY).to_csv(index=False, lineterminator='\n')
    return hashlib.sha256(content.encode('utf-8')).hexdigest()


def frozen_customer_membership(references):
    """Export label-free frozen base groups; never bucket incoming customers."""
    required = CUSTOMER_KEY + ['split']
    groups = references[required].copy().astype('string').drop_duplicates()
    if (groups.empty or groups.isna().any().any()
            or any(groups[c].str.strip().eq('').any() for c in required)
            or groups.duplicated(CUSTOMER_KEY).any()
            or set(groups.split) != set(SPLITS)):
        raise ValueError('Expected one frozen split per nonempty base customer identity')
    return groups.sort_values(CUSTOMER_KEY).reset_index(drop=True)

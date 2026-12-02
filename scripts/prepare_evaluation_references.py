"""Prepare PROPOSED references for #155; never approve or evaluate final test."""

import argparse
import hashlib
import json
from pathlib import Path

from src.data.clean import clean_batch, load_batch
from src.data.join import join_labelled_orders
from src.ml.splits import candidate_references, reference_digest, frozen_customer_membership, SPLITS


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data-dir', type=Path, required=True)
    parser.add_argument('--output-dir', type=Path, required=True)
    parser.add_argument('--evaluation-config', type=Path,
                        help='Verify reproduction of an already approved reference; does not grant approval')
    args = parser.parse_args()
    # Fail on reruns rather than silently replace an approved or reviewed reference.
    if args.output_dir.exists():
        parser.error('Output directory exists; use a new proposal version')
    source_hashes = {}
    for name in ('customers', 'orders', 'labels'):
        with (args.data_dir / f'{name}_base.csv').open('rb') as source:
            source_hashes[name] = hashlib.file_digest(source, 'sha256').hexdigest()
    cleaned = clean_batch(load_batch(args.data_dir, 'base'))
    joined = join_labelled_orders(cleaned.customers, cleaned.orders, cleaned.labels).data
    references = candidate_references(joined)
    # No fraud counts, model errors, metrics or examples from final_test are inspected.
    summary = {
        'status': 'proposed_not_approved', 'algorithm': 'customer-sha256-v1',
        'seed': 42, 'source_sha256': source_hashes,
        'dataset_version': hashlib.sha256(json.dumps(source_hashes, sort_keys=True).encode()).hexdigest(),
        'reference_sha256': reference_digest(references),
        'rows': len(references), 'customers': len(references[['country_code', 'customer_id']].drop_duplicates()),
        'split_rows': references.split.value_counts().to_dict(),
        'split_customers': references.drop_duplicates(['country_code', 'customer_id']).split.value_counts().to_dict(),
        'nonfinal_class_counts': {}, 'files': {},
    }
    labels = references.merge(joined[['country_code', 'order_id', 'is_fraud']],
                              on=['country_code', 'order_id'], validate='one_to_one')
    for split in ('base_train_v1', 'base_selection_val_v1'):
        counts = labels.loc[labels.split.eq(split), 'is_fraud'].value_counts().to_dict()
        if set(counts) != {0, 1}:
            raise ValueError(f'{split} lacks both classes; review strategy before training')
        summary['nonfinal_class_counts'][split] = {str(k): int(v) for k, v in counts.items()}
    for name, expected in source_hashes.items():
        with (args.data_dir / f'{name}_base.csv').open('rb') as source:
            if hashlib.file_digest(source, 'sha256').hexdigest() != expected:
                raise ValueError(f'Source changed during reference preparation: {name}_base.csv')
    if args.evaluation_config:
        accepted = json.loads(args.evaluation_config.read_text(encoding='utf-8'))
        if accepted.get('status') != 'approved' or any(
                accepted.get(k) != summary[k] for k in
                ('source_sha256', 'dataset_version', 'reference_sha256', 'seed')):
            raise ValueError('Reproduction does not match the approved base reference')
        summary['status'] = 'reproduced_approved_membership_not_new_approval'
    args.output_dir.mkdir(parents=True, exist_ok=False)
    for split in SPLITS:
        path = args.output_dir / f'candidate_{split}.csv'
        references.loc[references.split.eq(split)].to_csv(path, index=False, lineterminator='\n')
        summary['files'][path.name] = hashlib.sha256(path.read_bytes()).hexdigest()
    if args.evaluation_config and summary['files'] != accepted['reference_files']:
        raise ValueError('Reproduced reference files differ from the approved hashes')
    groups = frozen_customer_membership(references)
    group_file = args.output_dir / 'frozen_base_customers_v1.csv'
    groups.to_csv(group_file, index=False, lineterminator='\n')
    summary['frozen_customer_membership'] = {
        'filename': group_file.name,
        'sha256': hashlib.sha256(group_file.read_bytes()).hexdigest(),
        'customers': len(groups), 'base_reference_sha256': summary['reference_sha256']}
    (args.output_dir / 'manifest.json').write_text(json.dumps(summary, indent=2), encoding='utf-8')
    print(json.dumps(summary, indent=2))


if __name__ == '__main__':
    main()

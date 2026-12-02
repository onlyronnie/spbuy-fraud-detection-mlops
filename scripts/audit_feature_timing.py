"""Timing-specific measurements on checksum-verified base files (#128).

Run from repository root: python -m scripts.audit_feature_timing --data-dir <base-dir>
No source writes, feature additions, model fitting or export-date inference.
"""
from pathlib import Path
import argparse, json, hashlib
import pandas as pd
from src.data.clean import clean_batch, load_batch
from src.data.join import join_labelled_orders
expected={'customers':'501c06997d496e127d3e1b2c28d34b47dfe0dcf124f90abf83de60867f557c7e','orders':'934d9143861feac2c00aaa9bf782418e52959d13cfa7fd47b67ebf79f10e67f8','labels':'cde4cc62977ba48f4402a8bac756518fceb5e899cdbeb420a773936d376d5ce4'}


def verify_source_hashes(folder, expected_hashes=None):
    """Reject unexpected input versions, including when Python runs with -O."""
    hashes = expected if expected_hashes is None else expected_hashes
    for name, sha in hashes.items():
        path = Path(folder) / f'{name}_base.csv'
        try:
            with path.open('rb') as source:
                actual = hashlib.file_digest(source, 'sha256').hexdigest()
        except OSError as error:
            raise ValueError(f'Cannot read source file {path.name}: {error.strerror}') from error
        if actual != sha:
            raise ValueError(f'SHA-256 mismatch for {path.name}; expected recorded base version')


def main():
    parser = argparse.ArgumentParser(
        description='Read-only timing measurements for PBI-06 #128; no snapshot cutoff inference.')
    parser.add_argument('--data-dir', type=Path, required=True)
    folder = parser.parse_args().data_dir
    try:
        verify_source_hashes(folder)
        result = measure(folder)
        verify_source_hashes(folder)
    except ValueError as error:
        parser.exit(2, f'Timing audit failed: {error}\n')
    print(json.dumps(result, indent=2))


def measure(folder):
    cleaned=clean_batch(load_batch(folder,'base'))
    c,o,l=cleaned.customers,cleaned.orders,cleaned.labels
    joined=join_labelled_orders(c,o,l).data
    first=pd.to_datetime(c.first_order_datetime)
    order=pd.to_datetime(o.order_date)
    f=pd.to_datetime(joined.first_order_datetime)
    d=pd.to_datetime(joined.order_date)
    same=f.dt.normalize().eq(d.dt.normalize())
    result={'source_hashes':expected,'customers':len(c),'orders':len(o),'labels':len(l),'joined_rows':len(joined),
    'order_min':str(order.min()),'order_max':str(order.max()),'order_missing':int(order.isna().sum()),
    'first_order_min':str(first.min()),'first_order_max':str(first.max()),'customers_first_order_missing':int(first.isna().sum()),
    'customers_first_order_after_last_order_day':int(first.dt.normalize().gt(order.max().normalize()).sum()),
    'joined_first_order_missing':int(f.isna().sum()),'joined_order_before_first_order_calendar_day':int(d.dt.normalize().lt(f.dt.normalize()).sum()),
    'joined_same_calendar_day':int(same.sum()),'joined_same_day_later_timestamp':int((same&f.gt(d)).sum()),
    'joined_refund_positive_fraud':int((joined.refund_value.gt(0)&joined.is_fraud.eq(1)).sum()),
    'joined_refund_positive_nonfraud':int((joined.refund_value.gt(0)&joined.is_fraud.eq(0)).sum()),
    'joined_fraud':int(joined.is_fraud.sum()),
    'customer_zero_orders_50d':int(c.num_orders_last_50days.eq(0).sum()),
    'joined_zero_orders_50d':int(joined.num_orders_last_50days.eq(0).sum()),
    'customer_cancel_count_gt_order_count':int(c.num_cancelled_orders_last_50days.gt(c.num_orders_last_50days).sum()),
    'customer_refund_count_gt_order_count':int(c.num_refund_orders_last_50days.gt(c.num_orders_last_50days).sum()),
    'as_of_or_snapshot_columns':[str(col) for col in c if any(x in str(col).lower() for x in ['snapshot','as_of','export','cutoff'])]}
    counts = l.groupby(["country_code", "customer_id"]).size().rename("file_label_count").reset_index()
    comparison = l.merge(counts, on=["country_code", "customer_id"], validate="many_to_one").merge(
     c[["country_code", "customer_id", "num_orders_last_50days"]],
     on=["country_code", "customer_id"], how="left", validate="many_to_one")
    less = comparison.num_orders_last_50days.lt(comparison.file_label_count).fillna(False)
    order_labels = o[["country_code", "order_id"]].merge(l, on=["country_code", "order_id"], validate="one_to_one")
    result["repeat_customers_all_labels"] = int(counts.file_label_count.gt(1).sum())
    result["repeat_customers_order_label_matches"] = int(order_labels.groupby(["country_code", "customer_id"]).size().gt(1).sum())
    result["repeat_customers_fully_matched"] = int(joined.groupby(["country_code", "customer_id"]).size().gt(1).sum())
    result["label_rows_counter_below_customer_total_label_count"] = int(less.sum())
    result["label_rows_counter_below_customer_total_percentage"] = float(100 * less.sum() / len(l))
    return result


if __name__ == "__main__":
    main()

"""#130: verify joined feature inputs and optional owner-supplied RDS readback.

Run from repository root: python -m scripts.verify_feature_inputs --help
No database access, writes, model fitting or credential handling occurs here.
"""
import argparse
import json
import pandas as pd

from src.data.clean import load_batch, clean_batch
from src.data.join import join_labelled_orders
from src.ml.verification import verify_features, reconcile_readback


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", required=True)
    parser.add_argument("--suffix", default="base")
    parser.add_argument("--readback", help="Complete identified-batch labelled_orders CSV export")
    parser.add_argument("--batch-id", help="Required with readback; base snapshot and order batch")
    args = parser.parse_args()
    if bool(args.readback) != bool(args.batch_id):
        parser.error("--readback and --batch-id must be supplied together")
    cleaned = clean_batch(load_batch(args.data_dir, args.suffix))
    joined = join_labelled_orders(cleaned.customers, cleaned.orders, cleaned.labels)
    result = {"join_counts": dict(zip(joined.report.check, joined.report.rows.astype(int))),
              "features": verify_features(joined.data), "readback_verified": False}
    if args.readback:
        # Preserve IDs and literal category tokens, including the string 'NA'.
        readback = pd.read_csv(args.readback, dtype="string", keep_default_na=False,
                              na_values=[""])
        result["readback"] = reconcile_readback(joined.data, readback, args.batch_id)
        result["readback_verified"] = True
    print(json.dumps(result))


if __name__ == "__main__":
    main()

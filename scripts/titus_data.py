"""Load the approved base training and selection partitions for Titus's V1 (PBI-19).

Every input is checked against the SHA-256 recorded in config/model_evaluation.json.
Only base_train_v1 and base_selection_val_v1 can be loaded: the final test stays sealed.
"""

import hashlib
from pathlib import Path

import pandas as pd

from src.data.clean import clean_batch, load_batch
from src.data.join import join_labelled_orders

KEYS = ["country_code", "order_id", "customer_id"]
ALLOWED = ("base_train_v1", "base_selection_val_v1")


def require_hash(path, expected):
    with open(path, "rb") as handle:
        actual = hashlib.file_digest(handle, "sha256").hexdigest()
    if actual != expected:
        raise SystemExit(f"Hash mismatch for {path.name}: expected {expected[:12]}, got {actual[:12]}")


def load_partitions(data_dir, reference_dir, config, references=ALLOWED):
    if not set(references) <= set(ALLOWED):
        raise SystemExit("Only the training and selection references may be loaded")
    for name, digest in config["source_sha256"].items():
        require_hash(Path(data_dir) / f"{name}_base.csv", digest)
    cleaned = clean_batch(load_batch(data_dir, "base"))
    joined = join_labelled_orders(cleaned.customers, cleaned.orders, cleaned.labels).data
    frames = []
    for reference in references:
        path = Path(reference_dir) / f"candidate_{reference}.csv"
        require_hash(path, config["reference_files"][path.name])
        members = pd.read_csv(path, dtype="string", keep_default_na=False)
        frame = members[KEYS].merge(joined, on=KEYS, how="inner", validate="one_to_one")
        if len(frame) != len(members):
            raise SystemExit(f"{path.name}: {len(members) - len(frame)} reference rows not found")
        frames.append(frame.reset_index(drop=True))
    return frames

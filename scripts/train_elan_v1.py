"""Train Elan's V1 (PBI-19, #160/#161) from the accepted evaluation references.

Checks every input hash against the accepted config (PBI-18 #350), builds the training
and selection frames, calls src.ml.models.elan_v1.train() and saves the result.
The final-test reference file is never opened.

    python -m scripts.train_elan_v1 --data-dir data/raw
        --reference-dir data/processed/evaluation_proposal_v2
        --evaluation-config config/model_evaluation.json
        --artifact-dir data/processed/models/elan_v1
"""

import argparse
import hashlib
import json
import sys
import time
from pathlib import Path

import pandas as pd

from src.data.clean import clean_batch, load_batch
from src.data.join import join_labelled_orders
from src.ml.models.elan_v1 import MODEL_VERSION, STUDENT_ID, train
from src.ml.training_contract import TrainingRequest

KEYS = ["country_code", "order_id", "customer_id"]
USED_REFERENCES = ("base_train_v1", "base_selection_val_v1")   # never base_final_test_v1


def require_hash(path, expected):
    with open(path, "rb") as handle:
        actual = hashlib.file_digest(handle, "sha256").hexdigest()
    if actual != expected:
        raise SystemExit(f"Hash mismatch for {path.name}: expected {expected[:12]}, got {actual[:12]}")


def load_frames(data_dir, reference_dir, config, references=USED_REFERENCES):
    """One frame per reference (default: train, selection), joined to the cleaned base orders."""
    if "base_final_test_v1" in references or not set(references) <= set(USED_REFERENCES):
        raise SystemExit("Only base_train_v1 and base_selection_val_v1 may be loaded here")
    for name, digest in config["source_sha256"].items():
        require_hash(Path(data_dir) / f"{name}_base.csv", digest)
    cleaned = clean_batch(load_batch(data_dir, "base"))
    joined = join_labelled_orders(cleaned.customers, cleaned.orders, cleaned.labels).data
    frames = []
    for reference in references:
        file = Path(reference_dir) / f"candidate_{reference}.csv"
        require_hash(file, config["reference_files"][file.name])
        members = pd.read_csv(file, dtype="string", keep_default_na=False)
        if not members["split"].eq(reference).all():
            raise SystemExit(f"{file.name} contains rows from another split")
        frame = members[KEYS].merge(joined, on=KEYS, how="inner", validate="one_to_one")
        if len(frame) != len(members):
            raise SystemExit(f"{file.name}: {len(members) - len(frame)} reference rows not in the joined base")
        frames.append(frame.reset_index(drop=True))
    return frames


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--data-dir", type=Path, required=True)
    parser.add_argument("--reference-dir", type=Path, required=True)
    parser.add_argument("--evaluation-config", type=Path, required=True)
    parser.add_argument("--artifact-dir", type=Path, required=True)
    args = parser.parse_args(argv)

    started = time.perf_counter()
    config = json.loads(args.evaluation_config.read_text(encoding="utf-8"))
    train_frame, selection_frame = load_frames(args.data_dir, args.reference_dir, config)
    print(f"train {len(train_frame):,} rows ({train_frame.is_fraud.astype(int).mean():.2%} fraud) | "
          f"selection {len(selection_frame):,} rows", file=sys.stderr, flush=True)

    request = TrainingRequest(STUDENT_ID, MODEL_VERSION, train_frame, selection_frame, config,
                              int(config["seed"]), config["dataset_version"], args.artifact_dir)
    result = train(request)
    result["seconds"] = round(time.perf_counter() - started, 1)
    args.artifact_dir.mkdir(parents=True, exist_ok=True)
    (args.artifact_dir / "result.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps(result, indent=2))
    return 0 if result["status"] == "success" else 1


if __name__ == "__main__":
    raise SystemExit(main())

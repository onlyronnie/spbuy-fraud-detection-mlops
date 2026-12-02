"""Train Titus's V1 (PBI-19) or V2 (PBI-25, --version v2) from the approved evaluation references.

    python -m scripts.train_titus_v1 --data-dir data/raw
        --reference-dir data/processed/evaluation_proposal_v2
        --artifact-dir data/processed/models/titus_v1/run1
"""

import argparse
import json
import time
from pathlib import Path

from scripts.titus_data import load_partitions
from src.ml.models import titus_v1, titus_v2
from src.ml.training_contract import TrainingRequest


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--data-dir", type=Path, required=True)
    parser.add_argument("--reference-dir", type=Path, required=True)
    parser.add_argument("--evaluation-config", type=Path, default=Path("config/model_evaluation.json"))
    parser.add_argument("--artifact-dir", type=Path, required=True)
    parser.add_argument("--version", choices=("v1", "v2"), default="v1")
    args = parser.parse_args(argv)
    model = titus_v1 if args.version == "v1" else titus_v2

    started = time.perf_counter()
    config = json.loads(args.evaluation_config.read_text(encoding="utf-8"))
    train_frame, selection_frame = load_partitions(args.data_dir, args.reference_dir, config)
    prepared = time.perf_counter()
    print(f"train {len(train_frame):,} rows | selection {len(selection_frame):,} rows", flush=True)

    request = TrainingRequest(model.STUDENT_ID, model.MODEL_VERSION, train_frame, selection_frame, config,
                              int(config["seed"]), config["dataset_version"], args.artifact_dir)
    result = model.train(request)
    result["seconds_prepare"] = round(prepared - started, 1)
    result["seconds_train_and_evaluate"] = round(time.perf_counter() - prepared, 1)
    if result["status"] == "success":
        (args.artifact_dir / "result.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps(result, indent=2))
    return 0 if result["status"] == "success" else 1


if __name__ == "__main__":
    raise SystemExit(main())

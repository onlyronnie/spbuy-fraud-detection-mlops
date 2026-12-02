"""Train Elan's V2 (PBI-25, #185) exactly like V1, with V2's settings.

Same inputs, hash checks and refusal of the final-test file as scripts/train_elan_v1.py.

    python -m scripts.train_elan_v2 --data-dir data/raw
        --reference-dir data/processed/evaluation_proposal_v2
        --evaluation-config config/model_evaluation.json
        --artifact-dir data/processed/models/elan_v2
"""

import argparse
import json
import sys
import time
from pathlib import Path

from scripts.train_elan_v1 import load_frames
from src.ml.models.elan_v1 import STUDENT_ID
from src.ml.models.elan_v2 import MODEL_VERSION, train
from src.ml.training_contract import TrainingRequest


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
    print(f"train {len(train_frame):,} rows | selection {len(selection_frame):,} rows", file=sys.stderr, flush=True)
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

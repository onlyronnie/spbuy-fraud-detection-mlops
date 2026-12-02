"""PBI-25 (Elan, #185) gate: does V2 beat V1 on TRAINING folds before the selection split is used?

Rules fixed in docs/model_diagnostics/elan.md before V2 was trained:
  1. precision at recall 0.60 (worst-fold threshold) must beat V1, and
  2. PH within-country AUC must beat V1.
Same 5 customer-grouped folds, seed and inputs for both. Selection and final test are not read.

    python -m scripts.check_elan_v2_gate --data-dir data/raw
        --reference-dir data/processed/evaluation_proposal_v2
        --evaluation-config config/model_evaluation.json
"""

import argparse
import json
import time
from pathlib import Path

from sklearn.metrics import roc_auc_score

from scripts.train_elan_v1 import load_frames
from src.ml.models import elan_v1, elan_v2
from src.ml.models.elan_v1 import choose_threshold, fraud_metrics, make_pipeline, out_of_fold_scores


def fold_summary(train, settings, seed, floor):
    started = time.perf_counter()
    y = train["is_fraud"].astype(int).to_numpy()
    scores, fold = out_of_fold_scores(train, seed, make=lambda s: make_pipeline(s, settings))
    threshold, per_fold = choose_threshold(y, scores, fold, floor)
    flagged = scores >= threshold
    return {"threshold": threshold, **fraud_metrics(y, flagged),
            "flagged_rate": float(flagged.mean()),
            "worst_fold_recall": min(f["recall_at_chosen"] for f in per_fold),
            "auc_overall": float(roc_auc_score(y, scores)),
            "auc_within_country": {c: float(roc_auc_score(y[(train.country_code == c).to_numpy()],
                                                          scores[(train.country_code == c).to_numpy()]))
                                   for c in sorted(train.country_code.unique())},
            "seconds": round(time.perf_counter() - started, 1)}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--data-dir", type=Path, required=True)
    parser.add_argument("--reference-dir", type=Path, required=True)
    parser.add_argument("--evaluation-config", type=Path, required=True)
    parser.add_argument("--evidence", type=Path, default=Path("docs/evidence/elan_v2_training_gate.json"))
    args = parser.parse_args(argv)

    config = json.loads(args.evaluation_config.read_text(encoding="utf-8"))
    (train,) = load_frames(args.data_dir, args.reference_dir, config, references=("base_train_v1",))
    seed, floor = int(config["seed"]), float(config["minimum_recall"])
    v1 = fold_summary(train, elan_v1.SETTINGS, seed, floor)
    v2 = fold_summary(train, elan_v2.SETTINGS, seed, floor)
    gate = {"precision_beats_v1": v2["precision"] > v1["precision"],
            "ph_auc_beats_v1": v2["auc_within_country"]["PH"] > v1["auc_within_country"]["PH"]}
    gate["passed"] = all(gate.values())
    evidence = {"data": "base_train_v1 out-of-fold, 5 customer-grouped folds; selection and final test not read",
                "changed_setting": elan_v2.CHANGED, "v1": v1, "v2": v2, "gate": gate}
    args.evidence.write_text(json.dumps(evidence, indent=2), encoding="utf-8")
    for name, s in (("V1", v1), ("V2", v2)):
        print(f"{name}: precision {s['precision']:.4f} recall {s['recall']:.4f} flagged {s['flagged_rate']:.1%} "
              f"AUC {s['auc_overall']:.4f} | " + " ".join(f"{c} {a:.3f}" for c, a in s["auc_within_country"].items())
              + f" | {s['seconds']} s")
    print("gate:", gate)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

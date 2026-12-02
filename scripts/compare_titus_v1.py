"""Choose Titus's V1 algorithm using TRAINING folds only (PBI-19).

Teammates already use gradient boosting, logistic regression and a decision tree, so those are
excluded. The selection split is not loaded here at all.

Rule, fixed before running: highest out-of-fold precision at recall 0.61. If the neural network
is within 0.003 of the best, keep the neural network (the most different from teammates' models).

    python -m scripts.compare_titus_v1 --data-dir data/raw
        --reference-dir data/processed/evaluation_proposal_v2 --output docs/evidence/titus_v1_comparison.json
"""

import argparse
import json
import time
from pathlib import Path

from sklearn.ensemble import RandomForestClassifier
from sklearn.naive_bayes import GaussianNB
from sklearn.pipeline import Pipeline

from scripts.titus_data import load_partitions
from src.ml.models import titus_v1


def random_forest(seed):
    model = RandomForestClassifier(n_estimators=60, max_depth=12, min_samples_leaf=100,
                                   n_jobs=-1, random_state=seed)
    return Pipeline([("prepare", titus_v1.make_preprocessor()), ("model", model)])


def naive_bayes(seed):
    return Pipeline([("prepare", titus_v1.make_preprocessor()), ("model", GaussianNB())])


CANDIDATES = {"neural_network_mlp": titus_v1.make_pipeline,
              "random_forest": random_forest,
              "gaussian_naive_bayes": naive_bayes}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--data-dir", type=Path, required=True)
    parser.add_argument("--reference-dir", type=Path, required=True)
    parser.add_argument("--evaluation-config", type=Path, default=Path("config/model_evaluation.json"))
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)

    config = json.loads(args.evaluation_config.read_text(encoding="utf-8"))
    (train,) = load_partitions(args.data_dir, args.reference_dir, config, ("base_train_v1",))
    labels = train["is_fraud"].astype(int).to_numpy()
    target = config["minimum_recall"] + titus_v1.RECALL_MARGIN
    rows = {}
    for name, make in CANDIDATES.items():
        started = time.perf_counter()
        scores, _ = titus_v1.out_of_fold_scores(train, config["seed"], make=make,
                                                folds=config["cv_folds"])
        threshold = titus_v1.threshold_for_recall(labels, scores, target)
        rows[name] = {**titus_v1.fraud_metrics(labels, scores, threshold), "threshold": threshold,
                      "seconds_5_folds": round(time.perf_counter() - started, 1)}
        print(name, json.dumps(rows[name]), flush=True)

    best = max(rows, key=lambda n: rows[n]["precision"])
    chosen = ("neural_network_mlp"
              if rows[best]["precision"] - rows["neural_network_mlp"]["precision"] <= 0.003 else best)
    report = {"data": "base_train_v1 out-of-fold only; selection and final test not loaded",
              "train_rows": len(train), "target_recall": target, "candidates": rows,
              "highest_precision": best, "chosen_by_rule": chosen}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print("chosen:", chosen)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

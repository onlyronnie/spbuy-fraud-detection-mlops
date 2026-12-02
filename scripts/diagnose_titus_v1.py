"""PBI-24 (Titus): where does V1 go wrong? TRAINING data only.

Out-of-fold scores on base_train_v1 give honest errors. A second check refits V1 on all training
rows with five different seeds to see how far the same threshold moves. The selection split is not
loaded again and the final test is never read. Only aggregate numbers are written.

    python -m scripts.diagnose_titus_v1 --data-dir data/raw
        --reference-dir data/processed/evaluation_proposal_v2 --output docs/evidence/titus_v1_diagnostics.json
"""

import argparse
import json
from pathlib import Path

from sklearn.metrics import roc_auc_score

from scripts.titus_data import load_partitions
from src.ml.features import build_features
from src.ml.models import titus_v1

SEEDS = (42, 43, 44, 45, 46)


def group_table(frame, labels, scores, flagged, column):
    rows = {}
    for name, index in frame.groupby(column, dropna=False).indices.items():
        y, f = labels[index], flagged[index]
        tp, fraud, flags = int((y & f).sum()), int(y.sum()), int(f.sum())
        rows[str(name)] = {
            "orders": len(index), "fraud_rate": fraud / len(index), "flagged_rate": flags / len(index),
            "recall": tp / fraud if fraud else None, "precision": tp / flags if flags else None,
            "missed_fraud": fraud - tp, "false_alarms": flags - tp,
            "auc_within_group": float(roc_auc_score(y, scores[index])) if 0 < fraud < len(index) else None}
    return rows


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
    scores, _ = titus_v1.out_of_fold_scores(train, config["seed"], folds=config["cv_folds"])
    threshold = titus_v1.threshold_for_recall(labels, scores, config["minimum_recall"] + titus_v1.RECALL_MARGIN)
    flagged = (scores >= threshold).astype(int)

    missed = scores[(labels == 1) & (flagged == 0)]
    features = build_features(train)
    seeds = {}
    for seed in SEEDS:
        model = titus_v1.make_pipeline(seed).fit(features, labels)
        refit = titus_v1.fraud_metrics(labels, model.predict_proba(features)[:, 1], threshold)
        seeds[str(seed)] = {k: refit[k] for k in ("recall", "precision", "flagged_rate", "pr_auc")}
        print("seed", seed, seeds[str(seed)], flush=True)

    report = {
        "data": "base_train_v1 only", "threshold": threshold,
        "out_of_fold": titus_v1.fraud_metrics(labels, scores, threshold),
        "auc_all_orders": float(roc_auc_score(labels, scores)),
        "missed_fraud_median_score": float(__import__("numpy").median(missed)),
        "missed_fraud_share_within_0.03_of_threshold": float((missed >= threshold - 0.03).mean()),
        "by_country": group_table(train, labels, scores, flagged, "country_code"),
        "by_collect_type": group_table(train, labels, scores, flagged, "collect_type"),
        "refit_on_all_training_rows_by_seed": seeds,
    }
    args.output.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps({k: v for k, v in report.items() if k != "refit_on_all_training_rows_by_seed"}, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

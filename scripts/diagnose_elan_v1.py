"""PBI-24 (Elan, #176): where does V1 make its mistakes? Training data only.

Uses the V1 design's out-of-fold scores on base_train_v1 (5 customer-grouped folds) and
V1's worst-fold threshold. The selection split is NOT read again (its single V1 result is
quoted from docs/evidence/elan_v1.json), and the final-test split is never read.

Writes aggregate evidence to docs/evidence/elan_v1_diagnostics.json and per-order error
examples to data/processed/diagnostics/elan_v1_error_examples.csv (Git-ignored).

    python -m scripts.diagnose_elan_v1 --data-dir data/raw
        --reference-dir data/processed/evaluation_proposal_v2
        --evaluation-config config/model_evaluation.json
"""

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.metrics import roc_auc_score

from scripts.train_elan_v1 import load_frames
from src.ml.models.elan_v1 import (choose_threshold, fraud_metrics, highest_threshold_for_recall,
                                   out_of_fold_scores)

VALUE_BANDS = ([-0.01, 2, 5, 10, 20, 50, float("inf")], ["<2", "2-5", "5-10", "10-20", "20-50", "50+"])
SEGMENTS = ["country_code", "collect_type", "value_band", "payment_method"]


def segment_table(d, column):
    rows = []
    for value, g in d.groupby(column, observed=True):
        fraud, flagged = g["y"] == 1, g["flag"] == 1
        rows.append({column: str(value), "orders": len(g), "fraud_rate": round(fraud.mean(), 4),
                     "flagged_rate": round(flagged.mean(), 4),
                     "recall": round((flagged & fraud).sum() / max(fraud.sum(), 1), 4),
                     "precision": round((flagged & fraud).sum() / flagged.sum(), 4) if flagged.sum() else None,
                     "missed_fraud": int((fraud & ~flagged).sum()), "false_alarms": int((flagged & ~fraud).sum())})
    return sorted(rows, key=lambda r: -r["orders"])


def per_country_threshold_estimate(d, floor):
    """Thresholds chosen per country on 4 folds, applied to the 5th (an honest estimate)."""
    flags = np.zeros(len(d), dtype=bool)
    for k in sorted(d["fold"].unique()):
        fit, held = d["fold"] != k, d["fold"] == k
        for country in d["country_code"].unique():
            f_rows, h_rows = fit & (d["country_code"] == country), held & (d["country_code"] == country)
            t = highest_threshold_for_recall(d.loc[f_rows, "y"].to_numpy(), d.loc[f_rows, "score"].to_numpy(), floor)
            flags[h_rows.to_numpy()] = d.loc[h_rows, "score"].to_numpy() >= t
    m = fraud_metrics(d["y"].to_numpy(), flags)
    return {**{k: round(v, 4) if isinstance(v, float) else v for k, v in m.items()},
            "flagged_rate": round(float(flags.mean()), 4)}


def diagnose(train, seed, floor):
    y = train["is_fraud"].astype(int).to_numpy()
    scores, fold = out_of_fold_scores(train, seed)
    threshold, _ = choose_threshold(y, scores, fold, floor)
    d = train.assign(y=y, score=scores, fold=fold, flag=(scores >= threshold).astype(int))
    d["value_band"] = pd.cut(d["order_value"].astype(float), *VALUE_BANDS)

    overall = fraud_metrics(y, d["flag"].to_numpy() == 1)
    errors = {"false_alarms": d[(d.y == 0) & (d.flag == 1)], "missed_fraud": d[(d.y == 1) & (d.flag == 0)]}
    share = {}
    for name, rows in errors.items():
        by_country = rows["country_code"].value_counts()
        share[name] = {"total": len(rows), "by_country": {c: int(n) for c, n in by_country.items()},
                       "score_quantiles_10_50_90": [round(float(q), 3) for q in rows["score"].quantile([.1, .5, .9])]}
    near = float(((threshold - errors["missed_fraud"]["score"]) < 0.1).mean())

    evidence = {
        "data": "base_train_v1 out-of-fold scores (5 customer-grouped folds); selection and final test not read",
        "threshold": threshold, "training_oof_metrics": overall,
        "auc_overall": round(float(roc_auc_score(y, scores)), 4),
        "auc_within_country": {c: round(float(roc_auc_score(g.y, g.score)), 4)
                               for c, g in d.groupby("country_code")},
        "errors": share, "missed_fraud_within_0_1_of_threshold": round(near, 4),
        "segments": {column: segment_table(d, column) for column in SEGMENTS},
        "per_country_threshold_estimate": per_country_threshold_estimate(d, floor),
    }
    return evidence, d


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--data-dir", type=Path, required=True)
    parser.add_argument("--reference-dir", type=Path, required=True)
    parser.add_argument("--evaluation-config", type=Path, required=True)
    parser.add_argument("--evidence", type=Path, default=Path("docs/evidence/elan_v1_diagnostics.json"))
    parser.add_argument("--examples", type=Path,
                        default=Path("data/processed/diagnostics/elan_v1_error_examples.csv"))
    args = parser.parse_args(argv)

    config = json.loads(args.evaluation_config.read_text(encoding="utf-8"))
    (train,) = load_frames(args.data_dir, args.reference_dir, config, references=("base_train_v1",))
    evidence, d = diagnose(train, int(config["seed"]), float(config["minimum_recall"]))
    selection = json.loads(Path("docs/evidence/elan_v1.json").read_text(encoding="utf-8"))["result"]["metrics"]
    evidence["selection_result_quoted_not_recomputed"] = selection

    args.evidence.write_text(json.dumps(evidence, indent=2), encoding="utf-8")
    # Per-order examples stay local (Git-ignored): 20 of each error type, highest-confidence first.
    args.examples.parent.mkdir(parents=True, exist_ok=True)
    columns = ["country_code", "order_id", "payment_method", "collect_type", "order_value",
               "num_items_ordered", "y", "score"]
    fp = d[(d.y == 0) & (d.flag == 1)].nlargest(20, "score").assign(error="false_alarm")
    fn = d[(d.y == 1) & (d.flag == 0)].nsmallest(20, "score").assign(error="missed_fraud")
    pd.concat([fp, fn])[["error", *columns]].to_csv(args.examples, index=False)

    print(json.dumps({k: evidence[k] for k in ("threshold", "auc_overall", "auc_within_country",
                                               "per_country_threshold_estimate")}, indent=2))
    print("errors:", json.dumps(evidence["errors"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

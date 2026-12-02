"""PBI-25 T02 (Veron): compare V1 and V2 on the SAME selection reference (base_selection_val_v1).

Loads both saved models (hash-checked against their result.json) and scores the selection split with
each model's own predict(), which applies that model's training-fold threshold. Prints:
  1. overall precision / recall / F1 / confusion counts for V1 and V2 (must equal each result.json)
  2. the same per country, to check the PBI-24 prediction that V2 catches more fraud in PH, MY and TH
  3. per country x payment method (combinations with at least 500 orders)
  4. the share of flags that are PK/BD orders
Nothing is trained or tuned here, and the final test is never read.

    python -m src.ml.models.veron_compare --data-dir data/raw --reference-dir <refs> ^
        --v1 artifacts/veron_v1/run2 --v2 artifacts/veron_v2/run4
"""
import argparse
import hashlib
import json
import math
import sys
from pathlib import Path

import joblib
import numpy as np
import pandas as pd

from src.ml.features import FEATURE_COLUMNS, build_features
from src.ml.models import veron_v1 as v1

INTEGER_METRICS = ("true_negatives", "false_positives", "false_negatives", "true_positives")


def load_checked(artifact_dir):
    """result.json and its saved model, only if the file still has the SHA-256 recorded at training."""
    result = json.loads((Path(artifact_dir) / "result.json").read_text(encoding="utf-8"))
    path = Path(result["artifact"]["path"])
    if hashlib.sha256(path.read_bytes()).hexdigest() != result["artifact"]["sha256"]:
        raise SystemExit(f"{path} changed since training (SHA-256 differs)")
    model = joblib.load(path)            # our own file, hash checked above
    if not hasattr(model, "threshold"):
        raise SystemExit(f"{path} was saved without its threshold; use a run saved as ThresholdedModel")
    return result, model


def segment_table(frame, keys, flagged, name):
    """Orders, fraud and, for one model, flag rate / recall / precision / misses / false alarms."""
    data = frame[keys].assign(fraud=frame["is_fraud"].astype(int).to_numpy(), flag=flagged)
    data["tp"] = data["fraud"] & data["flag"]
    grouped = data.groupby(keys, dropna=False).agg(orders=("fraud", "size"), fraud=("fraud", "sum"),
                                                   flagged=("flag", "sum"), caught=("tp", "sum"))
    return pd.DataFrame({
        "orders": grouped["orders"], "fraud_rate": grouped["fraud"] / grouped["orders"],
        f"{name}_flagged": grouped["flagged"] / grouped["orders"],
        f"{name}_recall": grouped["caught"] / grouped["fraud"].where(grouped["fraud"] > 0),
        f"{name}_precision": grouped["caught"] / grouped["flagged"].where(grouped["flagged"] > 0),
        f"{name}_missed": grouped["fraud"] - grouped["caught"],
        f"{name}_false_alarms": grouped["flagged"] - grouped["caught"],
    })


def compare(selection, models):
    """models: {"v1": (result, model), "v2": (result, model)}. Returns overall, by country, by combination."""
    x = build_features(selection)[list(FEATURE_COLUMNS)]
    y = selection["is_fraud"].astype(int).to_numpy()
    overall, by_country, by_combo = {}, [], []
    country = selection["country_code"].astype(str).to_numpy()
    for name, (result, model) in models.items():
        flagged = np.asarray(model.predict(x)).astype(int)
        metrics = v1.score(y, flagged)
        for key, logged in result["metrics"].items():   # same model + same rows => same numbers
            same = metrics[key] == logged if key in INTEGER_METRICS else math.isclose(metrics[key], logged)
            if not same:
                raise SystemExit(f"{name}: recomputed {key} differs from result.json; wrong model or data")
        flags = int(flagged.sum())
        metrics["pk_bd_share_of_flags"] = float(flagged[np.isin(country, ["PK", "BD"])].sum() / flags) if flags else 0.0
        metrics["threshold"] = float(model.threshold)
        overall[name] = metrics
        by_country.append(segment_table(selection, ["country_code"], flagged, name))
        by_combo.append(segment_table(selection, ["country_code", "payment_method"], flagged, name))
    join = lambda tables: tables[0].join(tables[1].drop(columns=["orders", "fraud_rate"]))
    combos = join(by_combo)
    return (pd.DataFrame(overall), join(by_country),
            combos[combos["orders"] >= 500].sort_values("orders", ascending=False))


def main(argv=None):
    parser = argparse.ArgumentParser(description="Compare Veron's V1 and V2 on the selection reference (PBI-25 T02).")
    parser.add_argument("--data-dir", default="data/raw")
    parser.add_argument("--reference-dir", required=True)
    parser.add_argument("--config", default=str(v1.CONFIG_PATH))
    parser.add_argument("--v1", required=True, help="V1 run folder, e.g. artifacts/veron_v1/run2")
    parser.add_argument("--v2", required=True, help="V2 run folder, e.g. artifacts/veron_v2/run4")
    parser.add_argument("--output", default="artifacts/veron_v2/comparison", help="Git-ignored folder")
    args = parser.parse_args(argv)

    models = {"v1": load_checked(args.v1), "v2": load_checked(args.v2)}
    selection = v1.build_request(args.data_dir, args.reference_dir, Path(args.output), args.config).selection
    overall, by_country, by_combo = compare(selection, models)

    output = Path(args.output)
    output.mkdir(parents=True, exist_ok=True)
    overall.to_csv(output / "overall.csv")
    by_country.to_csv(output / "by_country.csv")
    by_combo.to_csv(output / "by_country_payment.csv")
    pd.set_option("display.width", 200)
    rates = ["precision", "recall", "f1", "flagged_rate", "pk_bd_share_of_flags", "threshold"]
    print("Overall (selection split; both equal their result.json):\n", overall.loc[rates].round(4).to_string())
    print("\nConfusion counts:\n", overall.loc[list(INTEGER_METRICS)].astype(int).to_string())
    view = ["orders", "fraud_rate", "v1_recall", "v2_recall", "v1_flagged", "v2_flagged",
            "v1_false_alarms", "v2_false_alarms", "v1_missed", "v2_missed"]
    print("\nBy country:\n", by_country[view].round(3).to_string())
    print("\nBy country x payment method (>= 500 orders):\n", by_combo[view].round(3).to_string())
    print(f"\nSaved to {output}")
    return 0


if __name__ == "__main__":
    from src.ml.models import veron_compare as _module    # run under the real module name
    sys.exit(_module.main())

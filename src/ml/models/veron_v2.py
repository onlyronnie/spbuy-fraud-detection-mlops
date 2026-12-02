"""PBI-25 (Veron): V2 fraud model = V1 + country combinations, behind the PBI-33a training contract.

Why (PBI-24 diagnosis, docs/model_diagnostics/veron.md): V1 scores each clue on its own and adds the
results up, so a clue has to mean the same thing in every country. V1 got each country and each payment
method about right on its own, but combinations wrong (credit card: MY 200 real fraud vs 134 expected,
PH 415 vs 524). It ended up flagging mainly by country: 91% of its flags were PK/BD orders and 91% of
the fraud it missed was in PH, MY and TH.

What V2 changes. Everything else is copied from V1: the five PBI-06 inputs, imputation, scaling,
one-hot encoding, class_weight="balanced", the seed, the PBI-18 split and the selection reference.
  1. Combined clues, built inside the pipeline from the same five inputs, then one-hot encoded:
       country x payment method       e.g. "MY|credit card"
       country x order-value decile   e.g. "PH|v9"  (deciles as in the diagnosis; edges learned
                                                      from the TRAINING rows only)
     So the model can give credit card in MY a different weight from credit card in PH.
  2. Regularisation strength C chosen once on the 5 customer-grouped training folds (`choose-c`,
     the selection split is never opened), then fixed in SETTINGS. Every later retrain (ETL) uses the
     same recipe without repeating the search.
  3. A threshold with a safety margin: the LOWEST training fold must still reach recall 0.60.
     V1 only required the 5 folds together to reach it, and 4 of 6 customer groups fell just short.
     This supports change 1; on its own a threshold change would not count as a V2 (PBI-25).

Saved like V1: the fitted pipeline wrapped with its threshold (veron_v1.ThresholdedModel), so predict()
on the saved file gives exactly the reported decisions.

Pass rule written before V2 was trained (veron.md section 4): V2 is better if its selection recall is
at least 0.60 and its precision is above V1's 0.268.

Commands (repo root):
    python -m src.ml.models.veron_v2 choose-c --data-dir data/raw --reference-dir <refs>
    python -m src.ml.models.veron_v2 train --data-dir data/raw --reference-dir <refs> ^
        --artifact-dir artifacts/veron_v2/run1
"""
import argparse
import dataclasses
import json
import logging
import math
import sys
import time
from datetime import datetime
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import sklearn
from sklearn.base import BaseEstimator, TransformerMixin
from sklearn.compose import ColumnTransformer
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import GroupKFold
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder
from sklearn.utils.validation import check_is_fitted

from src.data.clean import clean_batch, load_batch
from src.data.join import join_labelled_orders
from src.ml.features import FEATURE_COLUMNS, build_features
from src.ml.models import veron_v1 as v1
from src.ml.training_contract import (CONTRACT_VERSION, ContractError, TrainingRequest,
                                      failure_result, validate_request, validate_result)

STUDENT_ID = "veron"
MODEL_VERSION = "veron-v2-logreg-crosses"
ARTIFACT_NAME = "veron_v2_pipeline.joblib"
VALUE_GROUPS = 10                      # order-value deciles, as in the PBI-24 diagnosis
CROSS_INPUTS = ["log_order_value", "payment_method", "country_code"]
C_GRID = (0.01, 0.03, 0.1, 0.3, 1.0)   # 1.0 is V1's value; smaller = stronger regularisation
C_SEARCH_EVIDENCE = Path("docs/evidence/veron_v2_c_search.json")
# C = 0.1 was chosen by `choose-c` on the training folds on 26 Nov 2026 (see C_SEARCH_EVIDENCE).
# The grid spanned < 0.001 out-of-fold precision, so C matters little here.
SETTINGS = {"C": 0.1, "class_weight": "balanced", "solver": "lbfgs", "max_iter": 1000}
log = logging.getLogger("spbuy.models.veron_v2")


def _text(values):
    """Category text; missing values get the label 'missing' (the same label V1's imputer uses)."""
    return values.astype(object).where(values.notna(), "missing").astype(str)


class CountryCrosses(BaseEstimator, TransformerMixin):
    """Turns country, payment method and order value into two combined categories.

    fit() learns only the decile edges of log_order_value from the rows it is given. In
    cross-validation each fold refits its own edges, so nothing is learned from held-out rows.
    The combining itself is a fixed rule (join two labels with "|"), not something learned.
    """

    def __init__(self, value_groups=VALUE_GROUPS):
        self.value_groups = value_groups

    def fit(self, X, y=None):
        amounts = pd.to_numeric(X["log_order_value"], errors="coerce").to_numpy(dtype=float)
        amounts = amounts[np.isfinite(amounts)]
        if amounts.size == 0:
            raise ValueError("No order values to split into groups")
        inner = np.linspace(0, 1, self.value_groups + 1)[1:-1]       # 0.1, 0.2, ... 0.9
        self.value_edges_ = np.unique(np.quantile(amounts, inner))   # ties can merge groups
        return self

    def transform(self, X):
        check_is_fitted(self, "value_edges_")
        country = _text(X["country_code"])
        payment = _text(X["payment_method"])
        amounts = pd.to_numeric(X["log_order_value"], errors="coerce").to_numpy(dtype=float)
        group = pd.Series(np.digitize(amounts, self.value_edges_), index=X.index)   # 0 = cheapest
        value = ("v" + group.astype(str)).where(np.isfinite(amounts), "missing")
        return pd.DataFrame({"country_x_payment": (country + "|" + payment).to_numpy(dtype=object),
                             "country_x_value": (country + "|" + value).to_numpy(dtype=object)},
                            index=X.index)

    def get_feature_names_out(self, input_features=None):
        return np.array(["country_x_payment", "country_x_value"], dtype=object)


def build_pipeline(seed, C=None):
    """V1's preprocessing unchanged (amount, per_item, categories) plus one branch for the
    combined clues. Only the model's C differs from V1."""
    v1_branches = v1.build_pipeline(seed).named_steps["prepare"].transformers
    crosses = Pipeline([
        ("combine", CountryCrosses(VALUE_GROUPS)),
        ("encode", OneHotEncoder(handle_unknown="ignore")),   # unseen combination -> all zeros
    ])
    prepare = ColumnTransformer([*v1_branches, ("crosses", crosses, CROSS_INPUTS)])
    settings = {**SETTINGS, "C": SETTINGS["C"] if C is None else C}
    return Pipeline([("prepare", prepare), ("model", LogisticRegression(random_state=seed, **settings))])


def out_of_fold(x, y, groups, folds, seed, C=None):
    """Score every training order with a model that never saw that order's customer.
    Same customer-grouped folds as V1 (GroupKFold on country|customer). Also returns the
    fold number of each order so each fold can be checked separately."""
    scores = np.empty(len(y), dtype=float)
    fold_of = np.empty(len(y), dtype=int)
    for k, (fit_rows, held_rows) in enumerate(GroupKFold(n_splits=folds).split(x, y, groups)):
        model = build_pipeline(seed, C).fit(x.iloc[fit_rows], y[fit_rows])
        scores[held_rows] = model.predict_proba(x.iloc[held_rows])[:, 1]
        fold_of[held_rows] = k
    return scores, fold_of


def fold_threshold(y, scores, floor):
    """Highest threshold at which this fold still catches at least `floor` of its fraud.
    That is the score of the n-th highest-scored fraud order, n = ceil(floor x fraud count)."""
    fraud_scores = np.sort(scores[y == 1])[::-1]
    if fraud_scores.size == 0:
        raise ContractError("A training fold has no fraud orders")
    needed = math.ceil(round(floor * fraud_scores.size, 9))
    return float(fraud_scores[needed - 1])


def worst_fold_threshold(y, scores, fold_of, floor):
    """The lowest of the per-fold thresholds, so EVERY fold reaches the recall floor."""
    per_fold = [fold_threshold(y[fold_of == k], scores[fold_of == k], floor) for k in np.unique(fold_of)]
    return min(per_fold), per_fold


def fold_recalls(y, scores, fold_of, threshold):
    return [v1.score(y[fold_of == k], scores[fold_of == k] >= threshold)["recall"]
            for k in np.unique(fold_of)]


def choose_c(train_frame, config, seed, grid=C_GRID):
    """Try each C on the customer-grouped TRAINING folds only. Keep the C with the highest
    out-of-fold precision at its worst-fold threshold; ties go to the smaller C (stronger
    regularisation, the simpler model). The selection split is not an argument, so it cannot be used."""
    floor = float(config["minimum_recall"])
    folds = int(config.get("cv_folds", 5))
    x = build_features(train_frame)[list(FEATURE_COLUMNS)]
    y = train_frame["is_fraud"].astype(int).to_numpy()
    groups = v1.customer_groups(train_frame)
    rows = []
    for c in grid:
        started = time.perf_counter()
        scores, fold_of = out_of_fold(x, y, groups, folds, seed, c)
        threshold, _ = worst_fold_threshold(y, scores, fold_of, floor)
        pooled = v1.score(y, scores >= threshold)
        rows.append({"C": c, "threshold": threshold, "cv_precision": pooled["precision"],
                     "cv_recall": pooled["recall"], "cv_flagged_rate": pooled["flagged_rate"],
                     "fold_recalls": fold_recalls(y, scores, fold_of, threshold),
                     "seconds": round(time.perf_counter() - started, 1)})
        log.info("C=%s precision %.4f recall %.4f (%.1f s)", c, pooled["precision"], pooled["recall"],
                 rows[-1]["seconds"])
    best = max(rows, key=lambda row: (row["cv_precision"], -row["C"]))
    return best["C"], rows


def train(request: TrainingRequest) -> dict:
    """PBI-33a entry point. Returns the contract's JSON-serializable result dict."""
    started = time.perf_counter()
    try:
        validate_request(request)
    except ContractError:
        return failure_result(request, "INVALID_REQUEST")
    artifact = request.artifact_dir / ARTIFACT_NAME
    if artifact.exists():
        return failure_result(request, "ARTIFACT_EXISTS")    # never overwrite earlier evidence

    config = request.evaluation_config
    floor = float(config["minimum_recall"])
    folds = int(config.get("cv_folds", 5))
    try:
        x_train = build_features(request.train)[list(FEATURE_COLUMNS)]
        y_train = request.train["is_fraud"].astype(int).to_numpy()
        x_select = build_features(request.selection)[list(FEATURE_COLUMNS)]
        y_select = request.selection["is_fraud"].astype(int).to_numpy()

        # Threshold from training only, with the worst fold still at the recall floor.
        scores, fold_of = out_of_fold(x_train, y_train, v1.customer_groups(request.train), folds,
                                      request.seed)
        threshold, fold_thresholds = worst_fold_threshold(y_train, scores, fold_of, floor)
        pooled = v1.score(y_train, scores >= threshold)

        pipeline = build_pipeline(request.seed).fit(x_train, y_train)
        metrics = v1.score(y_select, pipeline.predict_proba(x_select)[:, 1] >= threshold)
    except ContractError:
        return failure_result(request, "THRESHOLD_NOT_FOUND")
    except Exception:                       # no raw exception text in the result (contract)
        log.exception("V2 training failed")
        return failure_result(request, "TRAINING_FAILED")

    request.artifact_dir.mkdir(parents=True, exist_ok=True)
    joblib.dump(v1.ThresholdedModel(pipeline, threshold), artifact)
    prepare = pipeline.named_steps["prepare"]
    crosses = prepare.named_transformers_["crosses"]
    model = pipeline.named_steps["model"]
    result = {
        "contract_version": CONTRACT_VERSION, "student_id": request.student_id,
        "model_version": request.model_version, "dataset_version": request.dataset_version,
        "status": "success", "metrics": metrics,
        "artifact": {"path": str(artifact), "sha256": v1.sha256_of(artifact)},
        "error": None, "demonstration": request.demonstration,
        "details": {
            "model": "LogisticRegression", "settings": SETTINGS, "seed": request.seed,
            "features": list(FEATURE_COLUMNS),
            "combined_clues": ["country_code x payment_method", "country_code x order-value decile"],
            "value_group_edges_sgd": [round(float(edge), 2)
                                      for edge in np.expm1(crosses.named_steps["combine"].value_edges_)],
            "combination_columns": len(crosses.named_steps["encode"].get_feature_names_out()),
            "encoded_columns": len(prepare.get_feature_names_out()),
            "threshold": threshold,
            "threshold_rule": f"highest threshold at which each of the {folds} customer-grouped "
                              f"training folds keeps recall >= {floor}",
            "fold_thresholds": fold_thresholds,
            "cv_precision": pooled["precision"], "cv_recall": pooled["recall"],
            "cv_fold_recalls": fold_recalls(y_train, scores, fold_of, threshold),
            "c_rule": f"chosen on the training folds by choose-c from {list(C_GRID)}",
            "protocol_version": config.get("protocol_version"),
            "selection_reference": config.get("selection_reference"),
            "reference_sha256": config.get("reference_sha256"),
            "train_rows": int(len(y_train)), "train_fraud": int(y_train.sum()),
            "converged": bool(model.n_iter_[0] < SETTINGS["max_iter"]),
            "sklearn": sklearn.__version__, "elapsed_seconds": round(time.perf_counter() - started, 1),
        },
    }
    try:
        validate_result(result)            # same check the runner applies, caught here first
    except ContractError:
        log.exception("V2 result does not follow the training contract")
        return failure_result(request, "INVALID_RESULT")
    return result


# ---------- runner: build inputs from the approved base references ----------

def load_training_rows(data_dir, reference_dir, config_path=v1.CONFIG_PATH):
    """Only the approved training partition (for choose-c). The selection file is never opened."""
    config = json.loads(Path(config_path).read_text(encoding="utf-8"))
    if v1.base_dataset_version(data_dir) != config["dataset_version"]:
        raise ContractError("Base CSVs differ from the approved dataset_version")
    cleaned = clean_batch(load_batch(data_dir, "base"))
    labelled = join_labelled_orders(cleaned.customers, cleaned.orders, cleaned.labels).data
    train_rows = v1.load_partition(labelled, reference_dir, "base_train_v1",
                                   config["reference_files"]["candidate_base_train_v1.csv"])
    return train_rows, config


def build_request(data_dir, reference_dir, artifact_dir, config_path=v1.CONFIG_PATH):
    """V1's request builder (same hash checks and partitions), with V2's model version."""
    request = v1.build_request(data_dir, reference_dir, artifact_dir, config_path)
    return dataclasses.replace(request, model_version=MODEL_VERSION)


def _warn_if_c_unconfirmed(evidence_path):
    path = Path(evidence_path)
    if not path.exists():
        log.warning("No C search found at %s; run choose-c first", path)
    elif json.loads(path.read_text(encoding="utf-8")).get("chosen_C") != SETTINGS["C"]:
        log.warning("SETTINGS C=%s differs from the C chosen in %s", SETTINGS["C"], path)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Veron's V2 (PBI-25): choose C on training folds, then train.")
    sub = parser.add_subparsers(dest="mode", required=True)
    for name in ("choose-c", "train"):
        command = sub.add_parser(name)
        command.add_argument("--data-dir", default="data/raw", help="folder with the three *_base.csv files")
        command.add_argument("--reference-dir", required=True, help="folder with candidate_base_*.csv (PBI-18)")
        command.add_argument("--config", default=str(v1.CONFIG_PATH))
    sub.choices["choose-c"].add_argument("--output", default=str(C_SEARCH_EVIDENCE))
    sub.choices["train"].add_argument("--artifact-dir", required=True,
                                      help="new, Git-ignored folder, e.g. artifacts/veron_v2/run1")
    sub.choices["train"].add_argument("--c-evidence", default=str(C_SEARCH_EVIDENCE))
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    try:
        if args.mode == "choose-c":
            train_rows, config = load_training_rows(args.data_dir, args.reference_dir, args.config)
            chosen, rows = choose_c(train_rows, config, int(config["seed"]))
            evidence = {
                "pbi": "PBI-25", "student": STUDENT_ID, "model_version": MODEL_VERSION,
                "recorded_at": datetime.now().isoformat(timespec="seconds"),
                "rule": "highest out-of-fold precision at the worst-fold threshold; ties -> smaller C",
                "grid": list(C_GRID), "chosen_C": chosen, "results": rows,
                "train_rows": int(len(train_rows)), "train_fraud": int(train_rows["is_fraud"].astype(int).sum()),
                "dataset_version": config["dataset_version"], "reference_sha256": config.get("reference_sha256"),
                "selection_split_used": False, "final_test_used": False, "sklearn": sklearn.__version__,
            }
            output = Path(args.output)
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_text(json.dumps(evidence, indent=2), encoding="utf-8")
            print(pd.DataFrame(rows).drop(columns="fold_recalls").to_string(index=False))
            print(f"\nChosen C = {chosen} (saved to {output})")
            if chosen != SETTINGS["C"]:
                print(f"Next: set SETTINGS['C'] = {chosen} in src/ml/models/veron_v2.py, then run train.")
            return 0
        request = build_request(args.data_dir, args.reference_dir, args.artifact_dir, args.config)
    except ContractError as error:
        log.error("Inputs not built: %s", error)
        return 1
    _warn_if_c_unconfirmed(args.c_evidence)
    result = train(request)
    print(json.dumps(result, indent=2))
    if result["status"] == "success":
        (request.artifact_dir / "result.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
        return 0
    return 1


if __name__ == "__main__":
    # Run main() from the module under its real name. Otherwise `python -m` runs this file as
    # "__main__" and the saved pipeline would point to __main__.CountryCrosses, which no other
    # program (MLflow logger, ETL, a teammate) can load.
    from src.ml.models import veron_v2 as _module
    sys.exit(_module.main())

"""PBI-24 (Veron): where does V1 go wrong? Uses training folds and the selection split only;
the final-test reference is never read (build_request loads train + selection only).

It reloads the V1 pipeline saved by veron_v1.py (SHA-256 checked) and produces, in
<artifact-dir>/diagnostics/:
  overall.json             selection metrics recomputed (must equal result.json) + fold spread
  folds.csv                recall/precision of each customer-grouped training fold at the V1 threshold
  segments_<name>.csv      per segment: orders, fraud rate, recall, precision, missed fraud, risk ratio
  value_bands.csv          the same by order-value decile
  false_positives.csv      the 10 highest-scored false alarms (inputs + score, no IDs)
  false_negatives.csv      the 10 lowest-scored missed frauds (inputs + score, no IDs)
  fold_recall.png, recall_by_order_value.png, recall_by_country_and_value.png,
  observed_vs_expected_payment_country.png

observed_vs_expected = real fraud in a segment / fraud the model expects there.
V1 is trained with class_weight="balanced", so its scores are inflated as if fraud were as common
as non-fraud. Each score is first converted back to a real-world probability with the standard
prior correction: p_real = p / (p + (1 - p) * k), k = non-fraud / fraud in training (about 8.1).
Expected fraud = sum of p_real. 1.0 = the model's expectation matches reality; above 1 = more fraud
than expected (under-rated); below 1 = less (over-rated). Logistic regression with one-hot inputs
matches each single category on average, so values far from 1 on COMBINATIONS (payment x country)
point to interactions an additive model cannot represent.

Usage (repo root):
    python -m src.ml.models.veron_v1_diagnostics --data-dir data/raw ^
        --reference-dir data/processed/evaluation_review_veron --artifact-dir artifacts/veron_v1/run1
"""
import argparse
import json
import sys
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from sklearn.model_selection import GroupKFold

from src.ml.features import FEATURE_COLUMNS, build_features
from src.ml.models.veron_mlflow import load_checked
from src.ml.models.veron_v1 import CONFIG_PATH, build_pipeline, build_request, customer_groups, score

SEGMENTS = {
    "payment_method": ["payment_method"],
    "collect_type": ["collect_type"],
    "country_code": ["country_code"],
    "payment_x_country": ["payment_method", "country_code"],
    "payment_x_country_x_collect": ["payment_method", "country_code", "collect_type"],
}
SPARSE = 100            # same small-segment rule as the PBI-40-42 analyses
INPUTS = ["order_value", "num_items_ordered", "payment_method", "collect_type", "country_code"]
BLUE, ORANGE, GREY, INK, MUTED = "#257de0", "#f47230", "#8c8c8c", "#191919", "#666666"


def real_probability(scores, weight_ratio):
    """Undo class_weight='balanced': odds_real = odds_balanced / k (standard prior correction)."""
    scores = np.clip(scores, 1e-12, 1 - 1e-12)
    return scores / (scores + (1 - scores) * weight_ratio)


def scored(part, scores, threshold, weight_ratio):
    """Inputs, label, score, real-world expected probability and the four confusion flags."""
    frame = part[INPUTS].copy()
    frame["is_fraud"] = part["is_fraud"].astype(int).to_numpy()
    frame["score"] = scores
    frame["expected"] = real_probability(scores, weight_ratio)
    frame["flagged"] = (scores >= threshold).astype(int)
    frame["tp"] = frame["flagged"] & frame["is_fraud"]
    frame["fp"] = frame["flagged"] & (1 - frame["is_fraud"])
    frame["fn"] = (1 - frame["flagged"]) & frame["is_fraud"]
    return frame


def segment_table(frame, keys):
    """Per-segment error profile, largest share of missed fraud first."""
    table = (frame.groupby(keys, dropna=False, observed=True)
             .agg(orders=("is_fraud", "size"), fraud=("is_fraud", "sum"), flagged=("flagged", "sum"),
                  true_positives=("tp", "sum"), false_positives=("fp", "sum"),
                  missed_fraud=("fn", "sum"), mean_score=("score", "mean"),
                  expected_fraud=("expected", "sum"))
             .reset_index())
    table["fraud_rate"] = table["fraud"] / table["orders"]
    table["flag_rate"] = table["flagged"] / table["orders"]
    table["recall"] = (table["true_positives"] / table["fraud"]).where(table["fraud"] > 0)
    table["precision"] = (table["true_positives"] / table["flagged"]).where(table["flagged"] > 0)
    table["share_of_missed_fraud"] = table["missed_fraud"] / max(int(frame["fn"].sum()), 1)
    table["observed_vs_expected"] = table["fraud"] / table["expected_fraud"]
    table["is_sparse"] = table["orders"] < SPARSE
    return table.sort_values(["missed_fraud", "orders"], ascending=False).reset_index(drop=True)


def with_deciles(frame, bands=10):
    """Order-value decile of each order (D1 = cheapest 10% of the selection split)."""
    cut = pd.qcut(frame["order_value"].astype(float), bands, duplicates="drop")
    labels = {interval: f"D{i + 1}" for i, interval in enumerate(cut.cat.categories)}
    return frame.assign(value_band=cut.astype(object).map(labels), value_range=cut.astype(str))


def value_bands(banded):
    table = segment_table(banded, ["value_band", "value_range"])
    order = table["value_band"].str[1:].astype(int)
    return table.assign(_order=order).sort_values("_order").drop(columns="_order").reset_index(drop=True)


def country_by_value(banded):
    """Same deciles split by country: separates an order-value effect from country mix."""
    table = segment_table(banded, ["country_code", "value_band"])
    order = table["value_band"].str[1:].astype(int)
    return table.assign(_order=order).sort_values(["country_code", "_order"]).drop(columns="_order").reset_index(drop=True)


def fold_spread(request, threshold, folds):
    """Recall/precision of each training fold at the V1 threshold (same folds as training)."""
    x = build_features(request.train)[list(FEATURE_COLUMNS)]
    y = request.train["is_fraud"].astype(int).to_numpy()
    rows = []
    splitter = GroupKFold(n_splits=folds).split(x, y, customer_groups(request.train))
    for number, (fit_rows, check_rows) in enumerate(splitter, start=1):
        model = build_pipeline(request.seed).fit(x.iloc[fit_rows], y[fit_rows])
        flagged = model.predict_proba(x.iloc[check_rows])[:, 1] >= threshold
        metrics = score(y[check_rows], flagged)
        rows.append({"fold": number, "orders": len(check_rows), "recall": metrics["recall"],
                     "precision": metrics["precision"], "flagged_rate": metrics["flagged_rate"]})
    return pd.DataFrame(rows)


def examples(frame, kind, n=10):
    if kind == "fp":
        rows = frame[frame["fp"] == 1].sort_values("score", ascending=False)
    else:
        rows = frame[frame["fn"] == 1].sort_values("score", ascending=True)
    return rows[INPUTS + ["score"]].head(n).reset_index(drop=True)


def _frame(ax, grid_axis):
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_color("#cccccc")
    ax.tick_params(colors=MUTED, labelsize=9)
    ax.grid(axis=grid_axis, color="#eeeeee", linewidth=0.8)
    ax.set_axisbelow(True)


def _titles(fig, title, subtitle):
    """Bold one-line takeaway, then a plain explanation of what is drawn.
    Returns where the plot area must stop (figure fraction) so nothing overlaps."""
    height = fig.get_size_inches()[1]
    fig.text(0.015, 1 - 0.12 / height, title, ha="left", va="top", fontsize=12, fontweight="bold", color=INK)
    fig.text(0.015, 1 - 0.45 / height, subtitle, ha="left", va="top", fontsize=8.5, color=MUTED, linespacing=1.4)
    lines = subtitle.count("\n") + 1
    return 1 - (0.45 + 0.2 * lines + 0.15) / height


def _money(value):
    return f"{value:,.0f}" if value >= 100 else f"{value:.2f}".rstrip("0").rstrip(".")


def chart_folds(folds, selection_recall, floor, threshold, path):
    rows = [(f"Training fold {int(r.fold)}  ({int(r.orders):,} orders)", r.recall, BLUE) for r in folds.itertuples()]
    rows.append(("Selection split  (V1's official result)", selection_recall, ORANGE))
    y = list(range(len(rows) + 1, 1, -1))
    y[-1] = 0.6                                                     # small gap before the selection row
    values = [value for _, value, _ in rows]
    lo = min(min(values), floor) - 0.008
    hi = max(max(values), floor) + 0.008

    fig, ax = plt.subplots(figsize=(8, 4.2), dpi=150)
    ax.axvspan(lo, floor, color="#f3f3f3", zorder=0)
    ax.text(lo + 0.0005, max(y) + 0.75, "below the floor", color=MUTED, fontsize=8, va="center")
    ax.axvline(floor, color=GREY, linewidth=1.2, linestyle="--", zorder=1)
    ax.text(floor + 0.0005, max(y) + 0.75, f"recall floor {floor:.2f}", color=INK, fontsize=8, va="center")
    for (label, value, color), row in zip(rows, y):
        ax.scatter([value], [row], s=70, color=color, zorder=3, edgecolor="white", linewidth=1.5)
        ax.text(value + 0.0012, row, f"{value:.3f}", va="center", fontsize=8.5, color=INK, zorder=4,
                bbox=dict(facecolor="white", edgecolor="none", pad=1))
    ax.set_yticks(y, [label for label, _, _ in rows])
    ax.set_ylim(0, max(y) + 1.2)
    ax.set_xlim(lo, hi)
    ax.xaxis.set_major_locator(matplotlib.ticker.MultipleLocator(0.005))
    ax.xaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: f"{v:.3f}"))
    ax.set_xlabel("recall = share of fraud orders caught", color=MUTED, fontsize=9)
    _frame(ax, "x")
    below = sum(value < floor for value in values)
    top = _titles(fig, f"{below} of {len(values)} customer groups fall below the recall floor at V1's threshold",
                  f"Each dot: the share of fraud V1 catches (score ≥ {threshold:.3f}) in a group of customers the "
                  "model did not train on.\nBlue = the 5 training folds used to choose the threshold. "
                  "Orange = the selection split, scored once with the final model.")
    fig.tight_layout(rect=(0, 0, 1, top))
    fig.savefig(path)
    plt.close(fig)


def chart_recall_by_value(bands, overall_recall, path):
    ranges = bands["value_range"].str.strip("(]").str.split(",", expand=True).astype(float)
    labels = [f"{_money(max(low, 0))}–{_money(high)}\nfraud {rate:.0%}"
              for low, high, rate in zip(ranges[0], ranges[1], bands["fraud_rate"])]
    x = np.arange(len(bands))
    fig, ax = plt.subplots(figsize=(9, 4.4), dpi=150)
    ax.bar(x, bands["recall"], color=BLUE, width=0.62, zorder=2)
    for i, value in enumerate(bands["recall"]):
        ax.text(i, value + 0.015, f"{value:.0%}", ha="center", va="bottom", fontsize=8.5, color=INK, zorder=4,
                bbox=dict(facecolor="white", edgecolor="none", pad=1))
    ax.axhline(overall_recall, color=GREY, linewidth=1.2, linestyle="--", zorder=3)
    ax.set_xticks(x, labels)
    ax.set_ylim(0, 1)
    ax.yaxis.set_major_formatter(matplotlib.ticker.PercentFormatter(1.0, decimals=0))
    ax.set_ylabel("share of fraud caught (recall)", color=MUTED, fontsize=9)
    ax.set_xlabel("order value range in SGD, cheapest group on the left  (under each range: that group's fraud rate)",
                  color=MUTED, fontsize=9)
    _frame(ax, "y")
    ax.tick_params(axis="x", labelsize=8)
    top = _titles(fig, "How much fraud V1 catches, by order value",
                  f"Selection orders split into {len(bands)} equal-sized groups by order value "
                  f"(about {int(bands['orders'].median()):,} orders each). Each bar: the share of that group's "
                  f"fraud that V1 flags.\nDashed line: V1's recall over all selection orders ({overall_recall:.0%}).")
    fig.tight_layout(rect=(0, 0, 1, top))
    fig.savefig(path)
    plt.close(fig)


def _range_labels(bands):
    ranges = bands["value_range"].str.strip("(]").str.split(",", expand=True).astype(float)
    return {band: f"{_money(max(low, 0))}–{_money(high)}"
            for band, low, high in zip(bands["value_band"], ranges[0], ranges[1])}


def chart_country_by_value(by_country, bands, path):
    """Rows: countries (highest fraud rate first). Columns: the same SGD value groups as the bar chart.
    Cell: share of that group's fraud V1 catches, with the group's real fraud rate underneath."""
    order = (by_country.groupby("country_code")[["fraud", "orders"]].sum()
             .assign(rate=lambda t: t["fraud"] / t["orders"]).sort_values("rate", ascending=False).index)
    columns = list(bands["value_band"])
    recall = by_country.pivot(index="country_code", columns="value_band", values="recall").loc[order, columns]
    fraud = by_country.pivot(index="country_code", columns="value_band", values="fraud_rate").loc[order, columns]
    names = _range_labels(bands)

    fig, ax = plt.subplots(figsize=(10, 0.55 * len(order) + 2.6), dpi=150)
    shades = matplotlib.colors.LinearSegmentedColormap.from_list("caught", ["#f2f6fc", BLUE])
    ax.imshow(recall.to_numpy(dtype=float), cmap=shades, vmin=0, vmax=1, aspect="auto")
    for i in range(len(order)):
        for j in range(len(columns)):
            caught, rate = recall.iat[i, j], fraud.iat[i, j]
            text = ("–" if pd.isna(caught) else f"{caught:.0%}") + f"\nfraud {rate:.0%}"
            ax.text(j, i, text, ha="center", va="center", fontsize=7.5, linespacing=1.3,
                    color="white" if not pd.isna(caught) and caught > 0.55 else INK)
    ax.set_xticks(range(len(columns)), [names[band] for band in columns], fontsize=8)
    ax.set_yticks(range(len(order)), list(order), fontsize=9)
    ax.tick_params(length=0, colors=MUTED)
    for side in ax.spines.values():
        side.set_visible(False)
    ax.set_xlabel("order value range in SGD, cheapest group on the left (same groups as the bar chart)",
                  color=MUTED, fontsize=9)
    top = _titles(fig, "Share of fraud V1 catches, by country and order value",
                  "Each cell: the share of that group's fraud V1 flags (darker = more caught), "
                  "and the group's real fraud rate underneath.\nCountries are ordered by overall fraud rate. "
                  "'–' = no fraud in that group.")
    fig.tight_layout(rect=(0, 0, 1, top))
    fig.savefig(path)
    plt.close(fig)


MIN_FRAUD = 30         # bars need at least this many frauds (real or expected) to be more than noise


def chart_observed_vs_expected(table, path, top=12):
    enough = (table["fraud"] >= MIN_FRAUD) | (table["expected_fraud"] >= MIN_FRAUD)
    data = table[~table["is_sparse"] & enough].copy()
    data["label"] = data["payment_method"].astype(str) + " · " + data["country_code"].astype(str)
    data = data.reindex(data["observed_vs_expected"].sub(1).abs().sort_values(ascending=False).index).head(top)
    data = data.sort_values("observed_vs_expected")
    fig, ax = plt.subplots(figsize=(8.5, 0.42 * len(data) + 2.2), dpi=150)
    values = data["observed_vs_expected"]
    colors = [BLUE if value > 1 else ORANGE for value in values]
    ax.barh(data["label"], values - 1, left=1, color=colors, height=0.6, zorder=2)
    ax.axvline(1, color=GREY, linewidth=1.2, zorder=3)
    for y, (ratio, fraud, expected) in enumerate(zip(values, data["fraud"], data["expected_fraud"])):
        # labels always sit right of the bar end or the 1.0 line, so they never hit the axis labels
        ax.text(max(ratio, 1) + 0.03, y, f"{int(fraud):,} real vs {expected:,.0f} expected",
                va="center", ha="left", fontsize=8, color=INK)
    lo, hi = values.min(), values.max()
    ax.set_xlim(min(0.5, lo - 0.05), max(1.5, hi) + 0.75)
    ax.xaxis.set_major_locator(matplotlib.ticker.MultipleLocator(0.5))
    ax.xaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: f"{v:.1f}×"))
    ax.set_xlabel("real fraud ÷ fraud V1 expected   (1.0× = V1 expected the right amount)", color=MUTED, fontsize=9)
    _frame(ax, "x")
    top = _titles(fig, "Where V1 expects the wrong amount of fraud: payment method × country",
                  "Blue, right of 1.0×: more fraud happened than V1 expected (under-rated, fraud gets missed).\n"
                  "Orange, left of 1.0×: less fraud than V1 expected (over-rated, false alarms). "
                  f"Top {len(data)} combinations with ≥{SPARSE} orders and ≥{MIN_FRAUD} frauds (real or expected).")
    fig.tight_layout(rect=(0, 0, 1, top))
    fig.savefig(path)
    plt.close(fig)


def diagnose(data_dir, reference_dir, artifact_dir, config_path=CONFIG_PATH):
    result, pipeline = load_checked(artifact_dir)
    details = result["details"]
    threshold = float(details["threshold"])
    request = build_request(data_dir, reference_dir, artifact_dir, config_path)
    if request.dataset_version != result["dataset_version"]:
        raise SystemExit("Data differs from the data V1 was trained on")
    out = Path(artifact_dir) / "diagnostics"
    out.mkdir(exist_ok=True)

    selection_scores = pipeline.predict_proba(build_features(request.selection)[list(FEATURE_COLUMNS)])[:, 1]
    train_fraud = int(details["train_fraud"])
    weight_ratio = (int(details["train_rows"]) - train_fraud) / train_fraud     # class_weight="balanced"
    selection = scored(request.selection, selection_scores, threshold, weight_ratio)
    recomputed = score(selection["is_fraud"].to_numpy(), selection["flagged"].to_numpy().astype(bool))
    if recomputed != result["metrics"]:
        raise SystemExit("Recomputed selection metrics differ from result.json; wrong model or data")

    folds = fold_spread(request, threshold, int(request.evaluation_config.get("cv_folds", 5)))
    folds.to_csv(out / "folds.csv", index=False)
    tables = {name: segment_table(selection, keys) for name, keys in SEGMENTS.items()}
    for name, table in tables.items():
        table.to_csv(out / f"segments_{name}.csv", index=False)
    banded = with_deciles(selection)
    bands = value_bands(banded)
    bands.to_csv(out / "value_bands.csv", index=False)
    by_country = country_by_value(banded)
    by_country.to_csv(out / "segments_country_x_value.csv", index=False)
    examples(selection, "fp").to_csv(out / "false_positives.csv", index=False)
    examples(selection, "fn").to_csv(out / "false_negatives.csv", index=False)

    floor = float(request.evaluation_config["minimum_recall"])
    chart_observed_vs_expected(tables["payment_x_country"], out / "observed_vs_expected_payment_country.png")
    chart_recall_by_value(bands, recomputed["recall"], out / "recall_by_order_value.png")
    chart_country_by_value(by_country, bands, out / "recall_by_country_and_value.png")
    chart_folds(folds, recomputed["recall"], floor, threshold, out / "fold_recall.png")

    combos = tables["payment_x_country"][~tables["payment_x_country"]["is_sparse"]]
    overall = {
        "model_version": result["model_version"], "threshold": threshold, "minimum_recall": floor,
        "selection": recomputed, "matches_result_json": True,
        "fold_recall_min": float(folds["recall"].min()), "fold_recall_max": float(folds["recall"].max()),
        "folds_below_floor": int((folds["recall"] < floor).sum()),
        "weight_ratio_k": weight_ratio,
        "overall_observed_vs_expected": float(selection["is_fraud"].sum() / selection["expected"].sum()),
        "payment_x_country_observed_vs_expected_range": [float(combos["observed_vs_expected"].min()),
                                                         float(combos["observed_vs_expected"].max())],
        "final_test_read": False,
    }
    (out / "overall.json").write_text(json.dumps(overall, indent=2), encoding="utf-8")
    return out, overall, tables, bands, folds, by_country


def main(argv=None):
    parser = argparse.ArgumentParser(description="Diagnose Veron's V1 on training folds and selection (PBI-24).")
    parser.add_argument("--data-dir", default="data/raw")
    parser.add_argument("--reference-dir", required=True)
    parser.add_argument("--artifact-dir", required=True)
    parser.add_argument("--config", default=str(CONFIG_PATH))
    args = parser.parse_args(argv)
    out, overall, tables, bands, folds, by_country = diagnose(args.data_dir, args.reference_dir,
                                                              args.artifact_dir, args.config)

    view = ["orders", "fraud_rate", "recall", "precision", "missed_fraud", "share_of_missed_fraud",
            "expected_fraud", "observed_vs_expected"]
    with pd.option_context("display.width", 200, "display.max_columns", 20, "display.float_format", "{:.3f}".format):
        print(json.dumps(overall, indent=2))
        print("\nTraining folds at the V1 threshold:\n", folds.to_string(index=False))
        for name in ("payment_method", "country_code", "collect_type"):
            print(f"\nBy {name}:\n", tables[name][[*SEGMENTS[name], *view]].to_string(index=False))
        combos = tables["payment_x_country"]
        print("\nPayment x country, top 10 by missed fraud (>=100 orders):\n",
              combos[~combos["is_sparse"]][["payment_method", "country_code", *view]].head(10).to_string(index=False))
        print("\nOrder-value deciles:\n", bands[["value_band", "value_range", *view]].to_string(index=False))
        for measure in ("orders", "fraud_rate", "recall", "flag_rate"):
            grid = by_country.pivot(index="country_code", columns="value_band", values=measure)
            grid = grid[sorted(grid.columns, key=lambda band: int(band[1:]))]
            print(f"\nCountry x value decile: {measure}\n", grid.to_string())
    print(f"\nSaved tables and charts to {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

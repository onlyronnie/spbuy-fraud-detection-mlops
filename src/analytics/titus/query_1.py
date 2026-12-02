"""PBI-40 (Titus): Which country and payment_method groups have the largest fraud-rate gaps
between verified and unverified customers?

Reads the current data from the RDS view labelled_orders on every run (no saved CSVs).
Inputs: mobile_verified, country_code, payment_method, is_fraud.
Output: a country x payment_method comparison (gap in percentage points, with counts and a
review priority) and a heatmap. Groups with too few unverified orders are shown but never ranked.
"""
import math
from pathlib import Path

import matplotlib
matplotlib.use("Agg")                      # draw to files only: no pop-up window (needed under Prefect)
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import seaborn as sns
from sqlalchemy import text

from src.db.connection import explained_errors

MIN_UNVERIFIED = 30        # fewer unverified orders than this: rate too noisy to rank
MIN_VERIFIED = 100         # same for the verified side
HIGH_GAP_PP = 10.0         # gap (percentage points) for HIGH priority
MEDIUM_GAP_PP = 5.0        # gap for MEDIUM priority
PLOT_MIN_UNV_PER_METHOD = 20   # chart only shows payment methods with at least this many unverified orders in total

SUMMARY_SQL = text("""
    SELECT country_code, payment_method, mobile_verified,
           COUNT(*)      AS total_orders,
           SUM(is_fraud) AS fraud_orders
    FROM labelled_orders
    WHERE mobile_verified IS NOT NULL
      AND payment_method IS NOT NULL
      AND flag_mobile_unrecognised = 0
    GROUP BY country_code, payment_method, mobile_verified
""")

EXCLUDED_SQL = text("""
    SELECT COUNT(*) AS total_rows,
           SUM(mobile_verified IS NULL OR payment_method IS NULL
               OR flag_mobile_unrecognised = 1) AS excluded_rows
    FROM labelled_orders
""")


def load_summary(engine):
    """One row per country x payment_method x mobile_verified, plus how many rows were left out."""
    with explained_errors(), engine.connect() as conn:
        summary = pd.read_sql(SUMMARY_SQL, conn)
        excl = pd.read_sql(EXCLUDED_SQL, conn).iloc[0]
    return summary, int(excl["total_rows"]), int(excl["excluded_rows"] or 0)


def wilson_low(fraud, total, z=1.96):
    """Lower end of the 95% Wilson interval for a fraud rate (safe for small counts)."""
    if total == 0:
        return float("nan")
    p = fraud / total
    centre = p + z * z / (2 * total)
    margin = z * math.sqrt(p * (1 - p) / total + z * z / (4 * total * total))
    return (centre - margin) / (1 + z * z / total)


def build_gaps(summary):
    """Turn the long summary into one row per country x payment_method with both sides side by side."""
    s = summary.copy()
    s["total_orders"] = s["total_orders"].astype(int)
    s["fraud_orders"] = s["fraud_orders"].astype(int)
    s["side"] = np.where(s["mobile_verified"].astype(int) == 1, "ver", "unv")
    wide = s.pivot_table(index=["country_code", "payment_method"], columns="side",
                         values=["total_orders", "fraud_orders"], aggfunc="sum", fill_value=0)
    wide.columns = [f"{a}_{b}" for a, b in wide.columns]
    wide = wide.reset_index()
    for col in ("total_orders_ver", "total_orders_unv", "fraud_orders_ver", "fraud_orders_unv"):
        if col not in wide:
            wide[col] = 0                  # a batch may have no unverified (or no verified) orders at all
    wide["rate_ver"] = wide["fraud_orders_ver"] / wide["total_orders_ver"].replace(0, np.nan)
    wide["rate_unv"] = wide["fraud_orders_unv"] / wide["total_orders_unv"].replace(0, np.nan)
    wide["gap_pp"] = (wide["rate_unv"] - wide["rate_ver"]) * 100
    wide["enough_data"] = ((wide["total_orders_unv"] >= MIN_UNVERIFIED)
                           & (wide["total_orders_ver"] >= MIN_VERIFIED))
    wide["unv_low"] = [wilson_low(f, t) for f, t in zip(wide["fraud_orders_unv"], wide["total_orders_unv"])]
    # a "clear" gap: even the low end of the unverified rate sits above the verified rate
    wide["clear_gap"] = wide["enough_data"] & (wide["unv_low"] > wide["rate_ver"])
    wide["priority"] = np.select(
        [wide["clear_gap"] & (wide["gap_pp"] >= HIGH_GAP_PP),
         wide["clear_gap"] & (wide["gap_pp"] >= MEDIUM_GAP_PP),
         wide["enough_data"]],
        ["HIGH", "MEDIUM", "low / no clear gap"], default="too few unverified orders")
    return wide


def headline(gaps):
    """Plain-language numbers, recalculated from the current data on every run."""
    ver_o, unv_o = gaps["total_orders_ver"].sum(), gaps["total_orders_unv"].sum()
    ver_f, unv_f = gaps["fraud_orders_ver"].sum(), gaps["fraud_orders_unv"].sum()
    lines = [f"Verified:   {ver_f:,}/{ver_o:,} fraud = {ver_f / ver_o:.1%}" if ver_o else "Verified: no orders"]
    if unv_o:
        lines.append(f"Unverified: {unv_f:,}/{unv_o:,} fraud = {unv_f / unv_o:.1%} "
                     f"({unv_o / (ver_o + unv_o):.2%} of orders)")
    else:
        lines.append("Unverified: no orders")
    usable = gaps[gaps["enough_data"]]
    lines.append(f"Groups with enough data (>= {MIN_UNVERIFIED} unverified and >= {MIN_VERIFIED} "
                 f"verified orders): {len(usable)} of {len(gaps)}")
    lines.append(f"Clear gaps (unverified rate clearly above verified): {int(gaps['clear_gap'].sum())}")
    return lines


def priorities(gaps):
    """Review list: groups with a clear gap, biggest gap first."""
    cols = ["country_code", "payment_method", "gap_pp", "rate_unv", "total_orders_unv",
            "fraud_orders_unv", "rate_ver", "total_orders_ver", "priority"]
    return (gaps[gaps["clear_gap"]].sort_values("gap_pp", ascending=False)[cols]
            .reset_index(drop=True))


def plot(gaps, path):
    """Heatmap of the gap (pp). Cells with too few unverified orders are grey and show only their count."""
    countries = sorted(gaps["country_code"].unique())
    unv_by_method = gaps.groupby("payment_method")["total_orders_unv"].sum().sort_values(ascending=False)
    methods = unv_by_method[unv_by_method >= PLOT_MIN_UNV_PER_METHOD].index.tolist()   # keep the chart readable
    gaps = gaps[gaps["payment_method"].isin(methods)]

    def grid(col, fill=None):
        g = gaps.pivot(index="country_code", columns="payment_method", values=col)
        g = g.reindex(index=countries, columns=methods)
        return g if fill is None else g.fillna(fill)

    gap = grid("gap_pp")
    ok = grid("enough_data", False).astype(bool)
    n_unv = grid("total_orders_unv", 0).astype(int)
    shown = gap.where(ok)

    labels = pd.DataFrame("", index=countries, columns=methods)
    for c in countries:
        for m in methods:
            if ok.loc[c, m]:
                labels.loc[c, m] = f"{gap.loc[c, m]:+.0f} pp\nn={n_unv.loc[c, m]}"
            elif n_unv.loc[c, m] > 0:
                labels.loc[c, m] = f"n={n_unv.loc[c, m]}"

    fig, ax = plt.subplots(figsize=(1.3 * len(methods) + 3, 0.9 * len(countries) + 3))
    has_values = bool(shown.notna().to_numpy().any())
    lim = max(10.0, float(np.nanmax(np.abs(shown.to_numpy(dtype=float))))) if has_values else 10.0
    sns.heatmap(shown, annot=labels, fmt="", cmap="RdBu_r", center=0, vmin=-lim, vmax=lim,
                linewidths=1, linecolor="white", mask=shown.isna(), ax=ax,
                cbar_kws={"label": "unverified minus verified fraud rate (pp)"}, annot_kws={"fontsize": 8})
    for i, c in enumerate(countries):                  # grey out cells without enough data
        for j, m in enumerate(methods):
            if not ok.loc[c, m]:
                ax.add_patch(plt.Rectangle((j, i), 1, 1, facecolor="#eeeeee", edgecolor="white",
                                           lw=1, hatch="//"))
                if labels.loc[c, m]:
                    ax.text(j + 0.5, i + 0.5, labels.loc[c, m], ha="center", va="center",
                            fontsize=7, color="#555555")
    ax.set_title("Fraud-rate gap: unverified vs verified customers\n"
                 f"(grey = fewer than {MIN_UNVERIFIED} unverified orders; n = unverified orders)")
    ax.set_xlabel("payment_method")
    ax.set_ylabel("country_code")
    plt.setp(ax.get_xticklabels(), rotation=40, ha="right")
    fig.tight_layout()
    fig.savefig(path, dpi=130)
    plt.close(fig)


def summary_from_groups(groups):
    """Same summary, total and excluded counts as load_summary(), from combined_read.load_groups()."""
    from src.analytics.titus.combined_read import regroup
    mask = (groups["mobile_verified"].notna() & groups["payment_method"].notna()
            & (groups["flag_mobile_unrecognised"] == 0))
    summary, total, excluded = regroup(groups, mask, ["country_code", "payment_method", "mobile_verified"])
    summary["mobile_verified"] = summary["mobile_verified"].astype("int64")
    return summary, total, excluded


def run(engine, out_dir="outputs/analytics/titus"):
    """Query, analyse, draw the chart, and return the report lines."""
    summary, total_rows, excluded = load_summary(engine)
    gaps = build_gaps(summary)
    return report_from_gaps(gaps, total_rows, excluded, out_dir)


def report_from_gaps(gaps, total_rows, excluded, out_dir="outputs/analytics/titus"):
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    plot(gaps, out / "query_1_gap_heatmap.png")
    lines = [f"Rows used: {total_rows - excluded:,} of {total_rows:,} (left out: missing or unrecognised "
             f"mobile_verified, or missing payment_method: {excluded:,})"] + headline(gaps)
    queue = priorities(gaps)
    lines.append("Review priorities (clear gaps, biggest first):" if len(queue)
                 else "No group has a clear gap with enough data this run.")
    for r in queue.itertuples():
        lines.append(f"  {r.priority}: {r.country_code} / {r.payment_method}: unverified {r.rate_unv:.1%} "
                     f"({r.fraud_orders_unv}/{r.total_orders_unv}) vs verified {r.rate_ver:.1%} "
                     f"({r.total_orders_ver:,}) = {r.gap_pp:+.1f} pp")
    return gaps, queue, lines


if __name__ == "__main__":
    from src.db.connection import get_engine
    _, _, report = run(get_engine())
    print("\n".join(report))

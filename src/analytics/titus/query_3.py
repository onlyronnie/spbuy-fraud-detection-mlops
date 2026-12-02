"""PBI-42 (Titus): Is the past refund-request frequency linked with fraud rate across payment methods?

Reads the current data from the RDS view labelled_orders on every run (no saved CSVs).
Inputs: num_refund_orders_last_50days, payment_method, is_fraud.
Output: fraud rate per refund-frequency band x payment method (with counts and sparse-group
cautions), a grouped bar chart, and a review rule for Trust & Safety.
"""
from pathlib import Path

import matplotlib
matplotlib.use("Agg")                      # draw to files only: no pop-up window (needed under Prefect)
import matplotlib.pyplot as plt
import pandas as pd
import seaborn as sns
from matplotlib.ticker import PercentFormatter
from sqlalchemy import text

from src.db.connection import explained_errors

RISK_MULTIPLIER = 2          # review groups at >= 2x the overall fraud rate
REVIEW_CAP_ORDERS = 30_000   # assumed maximum orders the review team can handle per refresh
SPARSE_MIN_ORDERS = 100      # groups with fewer orders are shown but not used for decisions
PLOT_MIN_ORDERS = 5_000      # only payment methods with this many orders are drawn (table keeps all)

REFUND_BANDS = ["0", "1", "2-3", "4+"]      # refund requests in the customer's last 50 days

SUMMARY_SQL = text("""
    SELECT
      payment_method,
      CASE WHEN num_refund_orders_last_50days = 0 THEN '0'
           WHEN num_refund_orders_last_50days = 1 THEN '1'
           WHEN num_refund_orders_last_50days <= 3 THEN '2-3'
           ELSE '4+' END AS refund_band,
      COUNT(*)      AS total_orders,
      SUM(is_fraud) AS fraud_orders
    FROM labelled_orders
    WHERE num_refund_orders_last_50days IS NOT NULL
      AND num_refund_orders_last_50days >= 0
      AND payment_method IS NOT NULL
      AND flag_invalid_number = 0 AND flag_negative_number = 0
      AND customer_flag_invalid_number = 0 AND customer_flag_negative_number = 0
    GROUP BY payment_method, refund_band
""")

TOTAL_SQL = text("SELECT COUNT(*) AS total_rows FROM labelled_orders")


def load_summary(engine):
    """One row per payment method x refund band, plus total and excluded row counts."""
    with explained_errors(), engine.connect() as conn:
        summary = pd.read_sql(SUMMARY_SQL, conn)
        total_rows = int(pd.read_sql(TOTAL_SQL, conn).iloc[0, 0])
    used = int(summary["total_orders"].astype(int).sum())
    return summary, total_rows, total_rows - used


def add_rates(summary):
    """Add fraud_rate and is_sparse."""
    df = summary.copy()
    df["total_orders"] = df["total_orders"].astype(int)
    df["fraud_orders"] = df["fraud_orders"].astype(int)
    df["fraud_rate"] = df["fraud_orders"] / df["total_orders"]
    df["is_sparse"] = df["total_orders"] < SPARSE_MIN_ORDERS
    df["refund_band"] = pd.Categorical(df["refund_band"], REFUND_BANDS, ordered=True)
    return df.sort_values(["payment_method", "refund_band"]).reset_index(drop=True)


def _rate(frame):
    return frame["fraud_orders"].sum() / frame["total_orders"].sum()


def headline(df):
    """Key numbers, recalculated from the current data on every run."""
    lines = []
    by_band = df.groupby("refund_band", observed=True)[["fraud_orders", "total_orders"]].sum()
    for band, row in by_band.iterrows():
        lines.append(f"Refund requests {band}: {row['fraud_orders']:,}/{row['total_orders']:,} "
                     f"= {row['fraud_orders'] / row['total_orders']:.1%} fraud")
    solid = df[~df["is_sparse"]]
    hi = solid[solid["refund_band"] == REFUND_BANDS[-1]].set_index("payment_method")["fraud_rate"]
    lo = solid[solid["refund_band"] == REFUND_BANDS[0]].set_index("payment_method")["fraud_rate"]
    both = pd.concat([hi, lo], axis=1, keys=["hi", "lo"]).dropna()
    higher = int((both["hi"] > both["lo"]).sum())
    lines.append(f"Fraud rate is higher at '{REFUND_BANDS[-1]}' than at '{REFUND_BANDS[0]}' refunds in "
                 f"{higher} of {len(both)} payment methods (methods with >= {SPARSE_MIN_ORDERS} orders in both)")
    return lines


def review_queue(df, cap=REVIEW_CAP_ORDERS):
    """Groups at >= 2x the overall rate (non-sparse), riskiest first, up to the review cap."""
    overall = _rate(df)
    threshold = RISK_MULTIPLIER * overall
    qualifying = (df[(~df["is_sparse"]) & (df["fraud_rate"] >= threshold)]
                  .sort_values("fraud_rate", ascending=False))
    within = qualifying["total_orders"].cumsum() <= cap
    queue, left_out = qualifying[within], qualifying[~within]
    orders, fraud = queue["total_orders"].sum(), queue["fraud_orders"].sum()
    lines = [f"Review rule: payment method x refund-frequency groups at >= {threshold:.2%} fraud "
             f"({RISK_MULTIPLIER}x overall {overall:.2%}), >= {SPARSE_MIN_ORDERS} orders, cap {cap:,} orders",
             f"Qualifying groups: {len(qualifying)} | in queue: {len(queue)} | left out by cap: {len(left_out)}"]
    if orders:
        used_orders, used_fraud = int(df["total_orders"].sum()), int(df["fraud_orders"].sum())
        lines.append(f"Queue: {orders:,} orders ({orders / used_orders:.1%} of the {used_orders:,} orders used) catch "
                     f"{fraud:,} fraud = {fraud / orders:.1%} hit rate, {fraud / used_fraud:.1%} of the {used_fraud:,} fraud cases used")
    for r in queue.itertuples():
        lines.append(f"  - {r.payment_method} / refunds {r.refund_band}: {r.fraud_rate:.2%} "
                     f"({r.fraud_orders:,}/{r.total_orders:,})")
    for r in left_out.itertuples():
        lines.append(f"  - LEFT OUT (cap): {r.payment_method} / refunds {r.refund_band}: "
                     f"{r.fraud_rate:.2%} ({r.fraud_orders:,}/{r.total_orders:,})")
    return queue, lines


def plot(df, path):
    """Grouped bars: fraud rate per payment method, one bar per refund band. Sparse bars hatched."""
    overall = _rate(df)
    review_threshold = RISK_MULTIPLIER * overall
    sizes = df.groupby("payment_method")["total_orders"].sum()
    methods = list(sizes[sizes >= PLOT_MIN_ORDERS].sort_values(ascending=False).index)
    fig, ax = plt.subplots(figsize=(13, 6))
    palette = sns.color_palette("YlOrRd", len(REFUND_BANDS))
    width = 0.8 / len(REFUND_BANDS)
    for i, band in enumerate(REFUND_BANDS):
        part = df[df["refund_band"] == band].set_index("payment_method").reindex(methods)
        xs = [j - 0.4 + width * (i + 0.5) for j in range(len(methods))]
        bars = ax.bar(xs, part["fraud_rate"].fillna(0), width * 0.95, color=palette[i],
                      edgecolor="white", label=f"{band} refunds")
        for bar, (_, row) in zip(bars, part.iterrows()):
            if pd.notna(row["fraud_rate"]):
                if row["is_sparse"]:
                    bar.set_hatch("//")
                    bar.set_edgecolor("black")
                    bar.set_alpha(0.5)
                ax.text(bar.get_x() + bar.get_width() / 2, bar.get_height() + 0.003,
                        f"{int(row['total_orders']):,}", ha="center", fontsize=6.5, rotation=90)
                if not row["is_sparse"] and row["fraud_rate"] >= review_threshold:       # a review-rule group: show its exact rate
                    ax.text(bar.get_x() + bar.get_width() / 2, bar.get_height() / 2, f"{row['fraud_rate']:.1%}",
                            ha="center", va="center", fontsize=7, fontweight="bold", rotation=90, color="black",
                            bbox=dict(boxstyle="round,pad=0.12", fc="white", alpha=0.75, lw=0))
    ax.axhline(overall, color="black", ls="--", lw=1, label=f"overall {overall:.1%}")
    ax.set_xticks(range(len(methods)))
    ax.set_xticklabels(methods, rotation=20, ha="right")
    ax.yaxis.set_major_formatter(PercentFormatter(1.0))
    ax.set_xlabel("payment_method\n"
                  f"(% inside a bar = fraud rate of a review-rule group, at or above {review_threshold:.2%} = "
                  f"{RISK_MULTIPLIER}x overall)")
    ax.set_ylabel("fraud rate")
    ax.set_title("Fraud rate by customer's past refund requests and payment method\n"
                 f"(numbers above bars = orders; hatched = fewer than {SPARSE_MIN_ORDERS} orders; "
                 f"methods under {PLOT_MIN_ORDERS:,} orders not drawn)")
    ax.legend(title="refund requests (last 50 days)", loc="upper left", bbox_to_anchor=(1.01, 1.0), frameon=False)   # outside, so it never covers a bar label
    fig.tight_layout()
    fig.savefig(path, dpi=130)
    plt.close(fig)


def report_from_summary(summary, total_rows, excluded, out_dir="outputs/analytics/titus"):
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    df = add_rates(summary)
    plot(df, out / "query_3_refund_payment.png")
    _, queue_lines = review_queue(df)
    lines = [f"Rows used: {total_rows - excluded:,} of {total_rows:,} (left out: missing values or flagged "
             f"invalid numbers: {excluded:,})"]
    lines += headline(df) + queue_lines
    return df, lines


def summary_from_groups(groups):
    """Same summary, total and excluded counts as load_summary(), from combined_read.load_groups()."""
    from src.analytics.titus.combined_read import regroup
    mask = groups["refund_band"].notna() & groups["payment_method"].notna() & (groups["numbers_ok"] == 1)
    return regroup(groups, mask, ["payment_method", "refund_band"])


def run(engine, out_dir="outputs/analytics/titus"):
    summary, total_rows, excluded = load_summary(engine)
    return report_from_summary(summary, total_rows, excluded, out_dir)


if __name__ == "__main__":
    from src.db.connection import get_engine
    _, report = run(get_engine())
    print("\n".join(report))

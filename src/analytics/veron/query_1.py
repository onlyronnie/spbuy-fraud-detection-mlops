"""PBI-40 (Veron): How does fraud rate vary by payment_method,
and does the pattern change by collect_type?

Reads live from the RDS labelled_orders view on every run.
"""
from pathlib import Path

import matplotlib
matplotlib.use("Agg")                      # draw to files only, no pop-up window (needed under Prefect)
import matplotlib.pyplot as plt
import pandas as pd
import seaborn as sns
from matplotlib.ticker import PercentFormatter
from sqlalchemy import text

from src.db.connection import get_engine

RISK_MULTIPLIER = 2          # review groups at >= 2x the overall fraud rate
REVIEW_CAP_ORDERS = 30_000   # assumed maximum orders the review team can handle per refresh
SPARSE_MIN_ORDERS = 100      # groups with fewer orders are shown but not used for decisions
HUE_ORDER = ["delivery", "pickup"]

SUMMARY_SQL = text("""
    SELECT payment_method, collect_type,
           COUNT(*)      AS total_orders,
           SUM(is_fraud) AS fraud_orders
    FROM labelled_orders
    WHERE payment_method IS NOT NULL
      AND collect_type IS NOT NULL
      AND flag_collect_unknown = 0
    GROUP BY payment_method, collect_type
""")

EXCLUDED_SQL = text("""
    SELECT COUNT(*) AS total_rows,
           SUM(payment_method IS NULL OR collect_type IS NULL
               OR flag_collect_unknown = 1) AS excluded_rows
    FROM labelled_orders
""")


def load_summary(engine):

    """Return one row per payment_method x collect_type, plus the excluded-row counts."""

    with engine.connect() as conn:
        summary = pd.read_sql(SUMMARY_SQL, conn)
        excluded = pd.read_sql(EXCLUDED_SQL, conn).iloc[0]
    return summary, int(excluded["total_rows"]), int(excluded["excluded_rows"] or 0)


def summary_from_groups(groups):
    """Same result as load_summary(), from combined_read.load_groups() (PBI-44 T03).

    The flow reads the view once for all three analyses. This applies this query's WHERE
    filter and GROUP BY in pandas; rows that fail the filter are the excluded rows.
    """
    keep = (groups["payment_method"].notna() & groups["collect_type"].notna()
            & (groups["flag_collect_unknown"] == 0))
    summary = (groups[keep].groupby(["payment_method", "collect_type"], as_index=False)
               [["total_orders", "fraud_orders"]].sum())
    return summary, int(groups["total_orders"].sum()), int(groups.loc[~keep, "total_orders"].sum())


def add_rates(summary):

    """Add fraud_rate and is_sparse to the payment x collect summary."""

    df = summary.copy()                                         # (a)
    df["total_orders"] = df["total_orders"].astype(int)         # (b)
    df["fraud_orders"] = df["fraud_orders"].astype(int)         # (b)
    df["fraud_rate"] = df["fraud_orders"] / df["total_orders"]  # (c)
    df["is_sparse"] = df["total_orders"] < SPARSE_MIN_ORDERS    # (d)
    return df                                                   # (e)


def headline(df):

    """Key numbers for Trust & Safety, recalculated from the current data on every run."""
    lines = []

    # (a) Overall fraud rate for pickup vs delivery
    by_collect = df.groupby("collect_type")[["fraud_orders", "total_orders"]].sum()

    for collect, row in by_collect.iterrows():
        rate = row["fraud_orders"] / row["total_orders"]
        lines.append(f"{collect}: {row['fraud_orders']:,}/{row['total_orders']:,} = {rate:.1%}")

    # (b) In how many payment methods is pickup riskier? (non-sparse pairs only)
    solid = (df[~df["is_sparse"]]
             .pivot(index="payment_method", columns="collect_type", values="fraud_rate")
             .reindex(columns=HUE_ORDER))    # both columns exist even if one collect type has no rows
    both = solid.dropna(subset=HUE_ORDER)
    higher = int((both["pickup"] > both["delivery"]).sum())
    lines.append(f"Pickup higher than delivery in {higher} of {len(both)} methods "
                 f"with >= {SPARSE_MIN_ORDERS} orders in both")

    # (c) Which single group contributes the most fraud orders?
    top = df.loc[df["fraud_orders"].idxmax()]
    share = top["fraud_orders"] / df["fraud_orders"].sum()
    lines.append(f"Largest fraud volume: {top['payment_method']} / {top['collect_type']} = "
                 f"{top['fraud_orders']:,} ({share:.1%} of all fraud)")
    
    return lines


def review_queue(df, cap=REVIEW_CAP_ORDERS):

    """Option D: groups at >= 2x the overall rate (non-sparse), riskiest first, up to the cap."""

    overall_rate = df["fraud_orders"].sum() / df["total_orders"].sum()
    threshold = RISK_MULTIPLIER * overall_rate

    qualifying = (df[(~df["is_sparse"]) & (df["fraud_rate"] >= threshold)]
                  .sort_values("fraud_rate", ascending=False))            # (a)
    within_cap = qualifying["total_orders"].cumsum() <= cap               # (b)

    queue = qualifying[within_cap]
    left_out = qualifying[~within_cap]

    orders = queue["total_orders"].sum()
    fraud = queue["fraud_orders"].sum()
    hit_rate = fraud / orders if orders else 0                            # (c)

    lines = [
        f"Review rule: >= {threshold:.1%} fraud rate ({RISK_MULTIPLIER}x overall {overall_rate:.1%}), "
        f">= {SPARSE_MIN_ORDERS} orders, cap {cap:,} orders",
        f"Qualifying groups: {len(qualifying)} | in queue: {len(queue)} | left out by cap: {len(left_out)}",
        f"Queue: {orders:,} orders, {fraud:,} fraud = {hit_rate:.1%} hit rate, "
        f"{fraud / df['fraud_orders'].sum():.1%} of all fraud",
    ]

    for r in queue.itertuples():
        lines.append(f"  - {r.payment_method} / {r.collect_type}: {r.fraud_rate:.1%} "
                     f"({r.fraud_orders:,}/{r.total_orders:,})")
        
    for r in left_out.itertuples():
        lines.append(f"  - LEFT OUT (cap): {r.payment_method} / {r.collect_type}: "
                     f"{r.fraud_rate:.1%} ({r.total_orders:,} orders)")
        
    return queue, lines


def plot(df, path):

    """Grouped horizontal bar chart of fraud rate; sparse groups hatched and labelled."""

    # Sort payment methods by their overall fraud rate (both collect types combined)
    overall = df.groupby("payment_method")[["fraud_orders", "total_orders"]].sum()
    order = (overall["fraud_orders"] / overall["total_orders"]).sort_values(ascending=False).index.tolist()
    overall_rate = df["fraud_orders"].sum() / df["total_orders"].sum()

    fig, ax = plt.subplots(figsize=(11, 10))
    sns.barplot(data=df, y="payment_method", x="fraud_rate", hue="collect_type",
                order=order, hue_order=HUE_ORDER, ax=ax)

    # One bar container per collect type; label each bar with fraud/total
    for level, bars in zip(HUE_ORDER, ax.containers):
        rows = (df[df["collect_type"] == level].set_index("payment_method")
                .reindex(order).dropna(subset=["total_orders"]))
        labels = [f"{int(r.fraud_orders):,}/{int(r.total_orders):,}" + (" (sparse)" if r.is_sparse else "")  
                  for r in rows.itertuples()]
        
        ax.bar_label(bars, labels=labels, padding=3, fontsize=8)

        for bar, sparse in zip(bars, rows["is_sparse"]):
            if sparse:
                bar.set_alpha(0.35)
                bar.set_hatch("//")

    ax.axvline(overall_rate, color="grey", linestyle="--", linewidth=1,
               label=f"All orders: {overall_rate:.1%}")
    
    ax.xaxis.set_major_formatter(PercentFormatter(1.0))
    ax.set_xlim(0, max(0.85, df["fraud_rate"].max() * 1.1))   # room for labels; never cuts off a bar
    ax.set_xlabel("Fraud rate (fraud orders / total orders)")
    ax.set_ylabel("Payment method (sorted by overall fraud rate)")
    ax.set_title("Fraud rate by payment method and collection type\n"
                 f"Hatched = sparse (< {SPARSE_MIN_ORDERS} orders), shown but not used for decisions")
    
    ax.legend(title="Collect type", loc="lower right")
    fig.tight_layout()

    Path(path).parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path, dpi=150)
    plt.close(fig)
    return path


if __name__ == "__main__":
    engine = get_engine()
    summary, total, excluded = load_summary(engine)
    result = add_rates(summary).sort_values("fraud_rate", ascending=False)
    print(f"Rows in view: {total:,} | excluded (NULL / unknown collect): {excluded:,}")
    print(result.to_string(index=False))

    print("\nHeadline:")
    for line in headline(result):
        print(" ", line)

    print("\nReview queue (option D, capped):")
    _, queue_lines = review_queue(result)
    for line in queue_lines:
        print(line)

    print("Chart saved:", plot(result, "outputs/veron/query_1_payment_collect.png"))

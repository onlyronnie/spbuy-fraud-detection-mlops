"""PBI-42 (Veron): For each payment_method, do high-order_value orders have
different fraud rates from lower-value orders?

Reads live from the RDS labelled_orders view on every run.
"""
from pathlib import Path

import matplotlib
matplotlib.use("Agg")                      # draw to files only, no pop-up window (needed under Prefect)
import matplotlib.pyplot as plt
import pandas as pd
import seaborn as sns
from sqlalchemy import text

from src.db.connection import get_engine

SPARSE_MIN_ORDERS = 100   # groups with fewer orders are shown but not used for decisions
BAND_ORDER = ["under 2", "2-5", "5-10", "10-20", "20-50", "50 and over"]   # same bands as Elan's PBI-40
REVIEW_BAND = "50 and over"     # option C: every order in this band is manually reviewed
WATCH_METHOD = "credit card"    # option C: small orders watched for a possible card-testing pattern
WATCH_BAND = "under 2"

SUMMARY_SQL = text("""
    SELECT payment_method,
           CASE
               WHEN order_value < 2  THEN 'under 2'
               WHEN order_value < 5  THEN '2-5'
               WHEN order_value < 10 THEN '5-10'
               WHEN order_value < 20 THEN '10-20'
               WHEN order_value < 50 THEN '20-50'
               ELSE '50 and over'
           END AS value_band,
           COUNT(*)      AS total_orders,
           SUM(is_fraud) AS fraud_orders
    FROM labelled_orders
    WHERE payment_method IS NOT NULL
      AND order_value IS NOT NULL
      AND order_value >= 0
    GROUP BY payment_method, value_band
""")

EXCLUDED_SQL = text("""
    SELECT COUNT(*) AS total_rows,
           SUM(payment_method IS NULL OR order_value IS NULL OR order_value < 0) AS excluded_rows
    FROM labelled_orders
""")


def load_summary(engine):

    """Return one row per payment_method x value_band, plus the excluded-row counts."""
    with engine.connect() as conn:
        summary = pd.read_sql(SUMMARY_SQL, conn)
        excluded = pd.read_sql(EXCLUDED_SQL, conn).iloc[0]

    return summary, int(excluded["total_rows"]), int(excluded["excluded_rows"] or 0)


def summary_from_groups(groups):
    """Same result as load_summary(), from combined_read.load_groups() (PBI-44 T03).

    The flow reads the view once for all three analyses. This applies this query's WHERE
    filter and GROUP BY in pandas; rows that fail the filter are the excluded rows.
    """
    keep = (groups["payment_method"].notna() & groups["value_band"].notna())
    summary = (groups[keep].groupby(["payment_method", "value_band"], as_index=False)
               [["total_orders", "fraud_orders"]].sum())
    return summary, int(groups["total_orders"].sum()), int(groups.loc[~keep, "total_orders"].sum())


def add_rates(summary):

    """Add fraud_rate and is_sparse; make value_band an ordered category."""
    df = summary.copy()
    df["total_orders"] = df["total_orders"].astype(int)
    df["fraud_orders"] = df["fraud_orders"].astype(int)
    df["fraud_rate"] = df["fraud_orders"] / df["total_orders"]
    df["is_sparse"] = df["total_orders"] < SPARSE_MIN_ORDERS
    df["value_band"] = pd.Categorical(df["value_band"], categories=BAND_ORDER, ordered=True)  # (a)
    return df


def headline(df):

    """Key numbers for Trust & Safety, recalculated from the current data on every run."""
    lines = ["Fraud rate by value band (all payment methods):"]

    # (a) Fraud rate per value band, all payment methods together
    bands = df.groupby("value_band", observed=True)[["fraud_orders", "total_orders"]].sum()
    all_fraud = df["fraud_orders"].sum()
    for band, r in bands.iterrows():
        lines.append(f"  {band:>12}: {r['fraud_orders']:,}/{r['total_orders']:,} = "
                     f"{r['fraud_orders'] / r['total_orders']:.1%} ({r['fraud_orders'] / all_fraud:.1%} of all fraud)")

    # (b) Per method: is the fraud rate higher in its top non-sparse band than its bottom one?
    solid = df[~df["is_sparse"]].sort_values("value_band")
    ends = solid.groupby("payment_method").agg(low=("fraud_rate", "first"), high=("fraud_rate", "last"),
                                               bands=("fraud_rate", "size"))
    ends = ends[ends["bands"] >= 2]
    rising = int((ends["high"] > ends["low"]).sum())
    lines.append(f"Fraud rate higher in the top band than the bottom band for {rising} of {len(ends)} "
                 f"payment methods (non-sparse bands only)")

    # (c) Riskiest non-sparse cells
    lines.append("Riskiest non-sparse groups:")
    for r in solid.sort_values("fraud_rate", ascending=False).head(5).itertuples():
        lines.append(f"  - {r.payment_method} / {r.value_band}: {r.fraud_rate:.1%} "
                     f"({r.fraud_orders:,}/{r.total_orders:,})")
        
    return lines


def decision(df):
    """Option C: review every order in REVIEW_BAND; watch WATCH_METHOD orders in WATCH_BAND."""
    lines = []
    band = df[df["value_band"] == REVIEW_BAND]
    orders, fraud = int(band["total_orders"].sum()), int(band["fraud_orders"].sum())
    if orders:
        lines.append(f"Decision: manually review every order of SGD {REVIEW_BAND.replace(' and over', '')} "
                     f"or more before fulfilment ({orders:,} orders, {fraud / orders:.1%} fraud, "
                     f"{fraud / df['fraud_orders'].sum():.1%} of all fraud).")
    else:
        lines.append(f"Decision: no orders in the '{REVIEW_BAND}' band this run; nothing to review.")

    watch = df[(df["payment_method"] == WATCH_METHOD) & ~df["is_sparse"]].set_index("value_band")
    if WATCH_BAND in watch.index:
        others = ", ".join(f"{watch.loc[b, 'fraud_rate']:.1%} ({b})" for b in BAND_ORDER[1:3]
                           if b in watch.index)
        lines.append(f"Watch: {WATCH_METHOD} orders {WATCH_BAND} = {watch.loc[WATCH_BAND, 'fraud_rate']:.1%} "
                     f"fraud vs {others or 'no comparison band'}; a rise could mean card testing "
                     f"(investigate, not proven by this data).")
    return lines


def plot(df, path):

    """Heatmap of fraud rate (payment_method x value band); sparse cells greyed out."""
    overall = df.groupby("payment_method")[["fraud_orders", "total_orders"]].sum()
    methods = (overall["fraud_orders"] / overall["total_orders"]).sort_values(ascending=False).index

    rates = df.pivot(index="payment_method", columns="value_band", values="fraud_rate").reindex(
        index=methods, columns=BAND_ORDER)
    
    sparse = df.pivot(index="payment_method", columns="value_band", values="is_sparse").reindex(
        index=methods, columns=BAND_ORDER).fillna(True).astype(bool)          # (a)
    
    labels = pd.DataFrame("", index=rates.index, columns=rates.columns)

    for r in df.itertuples():
        labels.loc[r.payment_method, r.value_band] = f"{r.fraud_rate:.0%}\n{r.total_orders:,}"

    fig, ax = plt.subplots(figsize=(10, max(4, 0.55 * len(methods) + 2)))
    ax.set_facecolor("#e6e6e6")                                              # (b)

    sns.heatmap(rates, mask=sparse, annot=labels, fmt="", cmap="Reds", vmin=0,
                linewidths=1, linecolor="white", annot_kws={"fontsize": 8},
                cbar_kws={"label": "Fraud rate", "format": "{x:.0%}"}, ax=ax)
    
    for (i, j), cell in pd.DataFrame(labels.values).stack().items():          # (c)
        if sparse.iat[i, j] and cell:
            ax.text(j + 0.5, i + 0.5, cell, ha="center", va="center", fontsize=8, color="#777777")

    ax.set_xlabel("Order value band (SGD)")
    ax.set_ylabel("Payment method (sorted by overall fraud rate)")
    ax.set_title("Fraud rate by payment method and order value\n"
                 f"Cell: fraud rate / orders. Grey = sparse (< {SPARSE_MIN_ORDERS} orders) or no orders")
    
    fig.tight_layout()
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path, dpi=150)
    plt.close(fig)
    return path


if __name__ == "__main__":
    engine = get_engine()
    summary, total, excluded = load_summary(engine)
    result = add_rates(summary).sort_values(["payment_method", "value_band"])
    print(f"Rows in view: {total:,} | excluded (NULL payment/value or negative value): {excluded:,}")
    print(result.to_string(index=False))
    print("\nHeadline:")
    for line in headline(result):
        print(" ", line)
    print()
    for line in decision(result):
        print(line)
    print("Chart saved:", plot(result, "outputs/veron/query_3_payment_value.png"))

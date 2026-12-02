"""PBI-41 (Veron): Which collect_type has the highest fraud rate within each country_code?

Reads live from the RDS labelled_orders view on every run.
"""
from pathlib import Path

import matplotlib
matplotlib.use("Agg")                      # draw to files only, no pop-up window (needed under Prefect)
import matplotlib.pyplot as plt
import pandas as pd
import seaborn as sns
from matplotlib.patches import Rectangle
from sqlalchemy import text

from src.db.connection import get_engine

SPARSE_MIN_ORDERS = 100   # groups with fewer orders are shown but not used for decisions
RISK_MULTIPLIER = 2       # same "2x overall rate" idea as query 1, so the two analyses are consistent
HUE_ORDER = ["delivery", "pickup"]

SUMMARY_SQL = text("""
    SELECT country_code, collect_type,
           COUNT(*)      AS total_orders,
           SUM(is_fraud) AS fraud_orders
    FROM labelled_orders
    WHERE country_code IS NOT NULL
      AND collect_type IS NOT NULL
      AND flag_collect_unknown = 0
    GROUP BY country_code, collect_type
""")

EXCLUDED_SQL = text("""
    SELECT COUNT(*) AS total_rows,
           SUM(country_code IS NULL OR collect_type IS NULL
               OR flag_collect_unknown = 1) AS excluded_rows
    FROM labelled_orders
""")


def load_summary(engine):

    """Return one row per country_code x collect_type, plus the excluded-row counts."""
    with engine.connect() as conn:
        summary = pd.read_sql(SUMMARY_SQL, conn)
        excluded = pd.read_sql(EXCLUDED_SQL, conn).iloc[0]
    return summary, int(excluded["total_rows"]), int(excluded["excluded_rows"] or 0)


def summary_from_groups(groups):
    """Same result as load_summary(), from combined_read.load_groups() (PBI-44 T03).

    The flow reads the view once for all three analyses. This applies this query's WHERE
    filter and GROUP BY in pandas; rows that fail the filter are the excluded rows.
    """
    keep = (groups["country_code"].notna() & groups["collect_type"].notna()
            & (groups["flag_collect_unknown"] == 0))
    summary = (groups[keep].groupby(["country_code", "collect_type"], as_index=False)
               [["total_orders", "fraud_orders"]].sum())
    return summary, int(groups["total_orders"].sum()), int(groups.loc[~keep, "total_orders"].sum())


def add_rates(summary):

    """Add fraud_rate, is_sparse and flag the riskiest non-sparse collect_type per country."""
    df = summary.copy()
    df["total_orders"] = df["total_orders"].astype(int)
    df["fraud_orders"] = df["fraud_orders"].astype(int)
    df["fraud_rate"] = df["fraud_orders"] / df["total_orders"]
    df["is_sparse"] = df["total_orders"] < SPARSE_MIN_ORDERS

    solid = df[~df["is_sparse"]]                                        # (a)
    top_index = solid.groupby("country_code")["fraud_rate"].idxmax()    # (b)
    df["is_top_in_country"] = df.index.isin(top_index)                  # (c)
    return df


def high_risk_countries(df):
    """Countries where even delivery is >= 2x the overall rate (non-sparse groups only).

    Returns (countries, threshold, overall_rate, rates); rates has one row per country
    that has both a delivery and a pickup rate.
    """
    overall_rate = df["fraud_orders"].sum() / df["total_orders"].sum()
    threshold = RISK_MULTIPLIER * overall_rate
    rates = (df[~df["is_sparse"]]
             .pivot(index="country_code", columns="collect_type", values="fraud_rate")
             .reindex(columns=HUE_ORDER))    # both columns exist even if one collect type has no rows
    rates = rates.dropna(subset=HUE_ORDER).sort_values("delivery", ascending=False)
    countries = rates.index[rates["delivery"] >= threshold].tolist()
    return countries, threshold, overall_rate, rates


def headline(df):

    """Key numbers for Trust & Safety, recalculated from the current data on every run."""
    lines = []
    high, threshold, overall_rate, rates = high_risk_countries(df)

    # (a) How often is pickup the riskiest collect type in a country?
    top = df[df["is_top_in_country"]]
    pickup_top = int((top["collect_type"] == "pickup").sum())
    lines.append(f"Pickup is the riskiest collect type in {pickup_top} of {len(top)} countries "
                 f"(groups with >= {SPARSE_MIN_ORDERS} orders)")

    # (b) Per country: pickup vs delivery and how many times riskier pickup is
    for country, r in rates.iterrows():
        lines.append(f"  {country}: pickup {r['pickup']:.1%} vs delivery {r['delivery']:.1%} "
                     f"({r['pickup'] / r['delivery']:.1f}x)")

    # (c) Countries where even delivery is at least 2x the overall rate
    lines.append(f"Countries where even delivery is >= {threshold:.1%} ({RISK_MULTIPLIER}x overall "
                 f"{overall_rate:.1%}): {', '.join(high) if high else 'none'}")


    # (c2) Size of the high-risk-country tier, split by collect type (option B)
    tier = df[df["country_code"].isin(high)]
    all_fraud = df["fraud_orders"].sum()

    for collect in HUE_ORDER:
        sub = tier[tier["collect_type"] == collect]
        orders, fraud = sub["total_orders"].sum(), sub["fraud_orders"].sum()

        if orders == 0:
            continue
        
        collect_fraud = df.loc[df["collect_type"] == collect, "fraud_orders"].sum()
        lines.append(f"High-risk countries ({', '.join(high)}) {collect}: {orders:,} orders, {fraud:,} fraud "
                     f"= {fraud / orders:.1%} | {fraud / collect_fraud:.1%} of all {collect} fraud, "
                     f"{fraud / all_fraud:.1%} of all fraud")


    # (d) Largest single source of fraud orders
    big = df.loc[df["fraud_orders"].idxmax()]
    share = big["fraud_orders"] / df["fraud_orders"].sum()
    lines.append(f"Largest fraud volume: {big['country_code']} / {big['collect_type']} = "
                 f"{big['fraud_orders']:,} ({share:.1%} of all fraud)")
    
    return lines


def decision(df):
    """One actionable Trust & Safety decision from the current data (option B: country tiers)."""
    high, threshold, _, _ = high_risk_countries(df)
    if not high:
        return [f"Decision: no country has delivery fraud >= {threshold:.1%} this run; "
                "no country-specific review needed."]
    tier = df[df["country_code"].isin(high)]
    pickup = tier[tier["collect_type"] == "pickup"]
    delivery = tier[tier["collect_type"] == "delivery"]
    countries = ", ".join(high)
    lines = []
    if pickup["total_orders"].sum():
        rate = pickup["fraud_orders"].sum() / pickup["total_orders"].sum()
        lines.append(f"Decision: manually review all pickup orders from {countries} before handover "
                     f"({pickup['total_orders'].sum():,} orders, {rate:.1%} fraud).")
    if delivery["total_orders"].sum():
        lines.append(f"Decision: apply stricter automated checks to delivery orders from {countries} "
                     f"({delivery['total_orders'].sum():,} orders, too many to review by hand).")
    return lines


def plot(df, path):

    """Heatmap of fraud rate (country x collect_type); each cell shows rate and fraud/total."""
    overall = df.groupby("country_code")[["fraud_orders", "total_orders"]].sum()
    countries = (overall["fraud_orders"] / overall["total_orders"]).sort_values(ascending=False).index

    rates = df.pivot(index="country_code", columns="collect_type", values="fraud_rate").reindex(
        index=countries, columns=HUE_ORDER)                                   # (a)
    labels = rates.copy().astype(object)                                      # (b)
    for r in df.itertuples():
        cell = f"{r.fraud_rate:.1%}\n{r.fraud_orders:,}/{r.total_orders:,}"
        if r.is_sparse:
            cell += "\n(sparse)"
        labels.loc[r.country_code, r.collect_type] = cell

    labels = labels.fillna("no orders")

    fig, ax = plt.subplots(figsize=(7, 6))
    sns.heatmap(rates, annot=labels, fmt="", cmap="Reds", vmin=0, linewidths=1, linecolor="white",
                cbar_kws={"label": "Fraud rate", "format": "{x:.0%}"}, ax=ax)  # (c)

    for r in df[df["is_top_in_country"]].itertuples():                         # (d)
        row = list(rates.index).index(r.country_code)
        col = HUE_ORDER.index(r.collect_type)
        ax.add_patch(Rectangle((col, row), 1, 1, fill=False, edgecolor="black", linewidth=2.5))

    ax.set_xlabel("Collect type")
    ax.set_ylabel("Country (sorted by overall fraud rate)")
    ax.set_title("Fraud rate by country and collection type\n"
                 f"Black border = riskiest collect type in that country (>= {SPARSE_MIN_ORDERS} orders)")
    
    fig.tight_layout()
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path, dpi=150)
    plt.close(fig)
    return path


if __name__ == "__main__":
    engine = get_engine()
    summary, total, excluded = load_summary(engine)
    result = add_rates(summary).sort_values(["country_code", "fraud_rate"], ascending=[True, False])
    print(f"Rows in view: {total:,} | excluded (NULL / unknown collect): {excluded:,}")
    print(result.to_string(index=False))
    print("\nHeadline:")
    for line in headline(result):
        print(" ", line)
    print()
    for line in decision(result):
        print(line)
    print("Chart saved:", plot(result, "outputs/veron/query_2_country_collect.png"))

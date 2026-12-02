"""PBI-44 T03 (Titus): one read of the live RDS for all three analyses.

Each query module's load_summary() sends two queries and each one scans the whole labelled_orders
view (a join of orders, labels and customer snapshots, about 950,000 rows), so a refresh scanned it
six times and took 107-124 s, too close to the 180 s limit when the RDS is busy.

GROUPS_SQL scans the view once and groups it by every column the three analyses use; a few
thousand rows come back. Each module's summary_from_groups() then applies its own filter and
grouping in pandas and returns the same summary, total and excluded counts as its load_summary().
The band edges are the same as in query_2.SUMMARY_SQL and query_3.SUMMARY_SQL. A NULL band means
the row has no valid value for that analysis, which is exactly the rows the analysis excludes.
"""
import pandas as pd
from sqlalchemy import text

from src.db.connection import explained_errors

GROUPS_SQL = text("""
    SELECT country_code, payment_method, mobile_verified, flag_mobile_unrecognised,
           CASE WHEN num_orders_last_50days > 0
                     AND num_cancelled_orders_last_50days IS NOT NULL
                     AND num_cancelled_orders_last_50days <= num_orders_last_50days THEN
                CASE WHEN num_cancelled_orders_last_50days = 0 THEN '0%'
                     WHEN num_cancelled_orders_last_50days / num_orders_last_50days <= 0.05 THEN '0-5%'
                     WHEN num_cancelled_orders_last_50days / num_orders_last_50days <= 0.15 THEN '5-15%'
                     ELSE '>15%' END
           END AS cancel_band,
           CASE WHEN order_value IS NULL THEN NULL
                WHEN order_value <= 3  THEN '<=3'
                WHEN order_value <= 6  THEN '3-6'
                WHEN order_value <= 10 THEN '6-10'
                WHEN order_value <= 20 THEN '10-20'
                ELSE '>20' END AS value_band,
           CASE WHEN num_refund_orders_last_50days IS NULL OR num_refund_orders_last_50days < 0 THEN NULL
                WHEN num_refund_orders_last_50days = 0 THEN '0'
                WHEN num_refund_orders_last_50days = 1 THEN '1'
                WHEN num_refund_orders_last_50days <= 3 THEN '2-3'
                ELSE '4+' END AS refund_band,
           (flag_invalid_number = 0 AND flag_negative_number = 0
            AND customer_flag_invalid_number = 0 AND customer_flag_negative_number = 0) AS numbers_ok,
           COUNT(*)      AS total_orders,
           SUM(is_fraud) AS fraud_orders
    FROM labelled_orders
    GROUP BY country_code, payment_method, mobile_verified, flag_mobile_unrecognised,
             cancel_band, value_band, refund_band, numbers_ok
""")


def load_groups(engine):
    """One scan of labelled_orders: orders and fraud orders per combination of grouping columns."""
    with explained_errors(), engine.connect() as conn:       # shared helper: no host or password in errors
        groups = pd.read_sql(GROUPS_SQL, conn)
    groups["total_orders"] = groups["total_orders"].astype("int64")
    groups["fraud_orders"] = groups["fraud_orders"].fillna(0).astype("int64")   # MySQL SUM -> DECIMAL
    return groups


def regroup(groups, mask, keys):
    """Rows kept by mask, summed per keys; returns (summary, total rows in view, excluded rows).

    Text keys are compared case-insensitively, like the database does for its own GROUP BY
    (the default MySQL collation). The SQL read can keep "card" and "CARD" in separate groups when
    another grouping column differs, so regrouping must merge them again, or the sparse-group and
    review decisions would differ from the original queries. One original spelling is kept."""
    total = int(groups["total_orders"].sum())
    kept = groups[mask].sort_values(keys, na_position="last", kind="stable").copy()
    folded = []
    for key in keys:
        name = f"_key_{key}"
        is_text = kept[key].dtype == object or pd.api.types.is_string_dtype(kept[key])
        kept[name] = kept[key].str.casefold() if is_text else kept[key]
        folded.append(name)
    summary = (kept.groupby(folded, dropna=False, sort=False)
               .agg({**{key: "first" for key in keys}, "total_orders": "sum", "fraud_orders": "sum"})
               .reset_index(drop=True))
    return summary[keys + ["total_orders", "fraud_orders"]], total, total - int(kept["total_orders"].sum())

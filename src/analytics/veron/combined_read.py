"""PBI-44 T03 (Veron): one read of the live RDS for all three analyses.

Each analysis's load_summary() runs two queries (summary + excluded rows), and every one of
them reads the whole labelled_orders view, a join of orders, labels and customer snapshots
(about 950,000 rows). Run one after another, a refresh scanned the view six times and took
94-170 s, close to the 180 s limit whenever the RDS was busy.

GROUPS_SQL scans the view once and groups it by every column the three analyses use. The
result is small (a few hundred rows). Each query module's summary_from_groups() then applies
its own filter and grouping in pandas and gets the same numbers as its load_summary().
The value bands are the same as in query_3.SUMMARY_SQL; NULL or negative values get no band,
which is exactly the rows query_3 excludes.
"""
import pandas as pd
from sqlalchemy import text

GROUPS_SQL = text("""
    SELECT payment_method, collect_type, country_code, flag_collect_unknown,
           CASE
               WHEN order_value IS NULL OR order_value < 0 THEN NULL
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
    GROUP BY payment_method, collect_type, country_code, flag_collect_unknown, value_band
""")


def load_groups(engine):
    """One scan of labelled_orders: orders and fraud orders per combination of grouping columns."""
    with engine.connect() as conn:
        groups = pd.read_sql(GROUPS_SQL, conn)
    groups["total_orders"] = groups["total_orders"].astype("int64")
    groups["fraud_orders"] = groups["fraud_orders"].fillna(0).astype("int64")   # MySQL SUM -> DECIMAL
    return groups

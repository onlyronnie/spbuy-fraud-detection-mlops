"""PBI-44 T03 (Titus): the single shared read gives the same numbers as each original query.

Builds a labelled_orders table in an in-memory SQLite database (payment_method and country_code
compare case-insensitively, like MySQL), including rows each analysis must exclude and values on the
band edges. For each analysis it compares load_summary() (two SQL queries) with summary_from_groups()
on combined_read.load_groups() (one query). No RDS needed.
"""
import random
import unittest

import pandas as pd
from sqlalchemy import create_engine, text
from sqlalchemy.pool import StaticPool

from src.analytics.titus import combined_read, query_1, query_2, query_3

ANALYSES = {
    "verified-gap": (query_1, ["country_code", "payment_method", "mobile_verified"]),
    "cancel-value": (query_2, ["cancel_band", "value_band"]),
    "refund-payment": (query_3, ["payment_method", "refund_band"]),
}
ROWS = 4000
CREATE = """CREATE TABLE labelled_orders (
    country_code TEXT COLLATE NOCASE, payment_method TEXT COLLATE NOCASE,
    mobile_verified INTEGER, flag_mobile_unrecognised INTEGER,
    num_orders_last_50days REAL, num_cancelled_orders_last_50days REAL, num_refund_orders_last_50days REAL,
    order_value REAL, flag_invalid_number INTEGER, flag_negative_number INTEGER,
    customer_flag_invalid_number INTEGER, customer_flag_negative_number INTEGER, is_fraud INTEGER)"""


def sample_rows(n=ROWS, seed=1519):
    rng = random.Random(seed)
    rows = []
    for _ in range(n):
        rows.append({
            # case variants of one value: the database treats them as the same group
            "country_code": rng.choice(["MY", "my", "PK", "pk", "BD", None]),
            "payment_method": rng.choice(["card", "CARD", "Card", "cash", "jazzcash wallet", None]),
            "mobile_verified": rng.choice([0, 1, 1, 1, None]),
            "flag_mobile_unrecognised": rng.choice([0, 0, 0, 1]),
            "num_orders_last_50days": rng.choice([None, 0.0, 1.0, 5.0, 20.0, 40.0]),
            # REAL values, so 1/20 = 0.05 and 3/20 = 0.15 sit exactly on the cancellation band edges
            "num_cancelled_orders_last_50days": rng.choice([None, 0.0, 1.0, 2.0, 3.0, 4.0, 50.0]),
            "num_refund_orders_last_50days": rng.choice([None, -1.0, 0.0, 1.0, 2.0, 3.0, 4.0, 9.0]),
            "order_value": rng.choice([None, -1.0, 0.0, 3.0, 3.01, 6.0, 10.0, 20.0, 20.01, 99.5]),
            "flag_invalid_number": rng.choice([0, 0, 0, 1]),
            "flag_negative_number": rng.choice([0, 0, 0, 1]),
            "customer_flag_invalid_number": rng.choice([0, 0, 0, None]),
            "customer_flag_negative_number": rng.choice([0, 0, 0, 1]),
            "is_fraud": int(rng.random() < 0.15),
        })
    return pd.DataFrame(rows)


def comparable(summary, keys):
    """Case-fold text keys, make counts whole numbers and sort (MySQL and SQLite return different types)."""
    out = summary[keys + ["total_orders", "fraud_orders"]].copy()
    out[["total_orders", "fraud_orders"]] = out[["total_orders", "fraud_orders"]].astype("int64")
    for key in keys:
        values = out[key].astype(object).where(out[key].notna(), "(none)")
        out[key] = values.astype(str).str.casefold()
    return out.sort_values(keys).reset_index(drop=True)


def make_engine(rows):
    engine = create_engine("sqlite://", poolclass=StaticPool)
    with engine.begin() as conn:
        conn.execute(text(CREATE))
        rows.to_sql("labelled_orders", conn, index=False, if_exists="append")
    return engine


class CombinedReadTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.engine = make_engine(sample_rows())
        cls.groups = combined_read.load_groups(cls.engine)

    @classmethod
    def tearDownClass(cls):
        cls.engine.dispose()

    def test_one_read_covers_every_row(self):
        self.assertEqual(int(self.groups["total_orders"].sum()), ROWS)
        self.assertEqual(self.groups["fraud_orders"].dtype.kind, "i")

    def test_each_analysis_matches_its_original_queries(self):
        for name, (module, keys) in ANALYSES.items():
            with self.subTest(analysis=name):
                old, old_total, old_excluded = module.load_summary(self.engine)
                new, new_total, new_excluded = module.summary_from_groups(self.groups)
                self.assertEqual((new_total, new_excluded), (old_total, old_excluded))
                pd.testing.assert_frame_equal(comparable(new, keys), comparable(old, keys))

    def test_sparse_group_decisions_match(self):
        for module in (query_2, query_3):
            with self.subTest(analysis=module.__name__):
                old = module.add_rates(module.load_summary(self.engine)[0])
                new = module.add_rates(module.summary_from_groups(self.groups)[0])
                self.assertEqual(len(old), len(new))
                self.assertEqual(int(old["is_sparse"].sum()), int(new["is_sparse"].sum()))


class CaseVariantTests(unittest.TestCase):
    """card and CARD differ in another grouping column (mobile_verified), so the SQL read keeps them apart;
    regrouping must merge them again, as the original query does."""

    def test_case_variants_are_merged_like_the_original_query(self):
        base = dict(country_code="PK", flag_mobile_unrecognised=0, num_orders_last_50days=20.0,
                    num_cancelled_orders_last_50days=1.0, num_refund_orders_last_50days=2.0, order_value=5.0,
                    flag_invalid_number=0, flag_negative_number=0, customer_flag_invalid_number=0,
                    customer_flag_negative_number=0)
        rows = pd.DataFrame([{**base, "payment_method": "card", "mobile_verified": 0, "is_fraud": 1},
                             {**base, "payment_method": "CARD", "mobile_verified": 1, "is_fraud": 0}])
        engine = make_engine(rows)
        try:
            old, _, _ = query_3.load_summary(engine)
            new, _, _ = query_3.summary_from_groups(combined_read.load_groups(engine))
            self.assertEqual(len(old), 1)
            self.assertEqual(len(new), 1)
            self.assertEqual((int(old["total_orders"].iloc[0]), int(old["fraud_orders"].iloc[0])), (2, 1))
            self.assertEqual((int(new["total_orders"].iloc[0]), int(new["fraud_orders"].iloc[0])), (2, 1))
        finally:
            engine.dispose()


if __name__ == "__main__":
    unittest.main()

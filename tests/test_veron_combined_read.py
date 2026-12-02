"""PBI-44 T03 (Veron): the single shared read gives the same numbers as the original queries.

Builds a labelled_orders table in an in-memory SQLite database, including rows each analysis
must exclude (missing payment method, unknown or missing collect type, missing or negative
order value, values on every band edge). Then, for each analysis, compares its original
load_summary() (two SQL queries) with summary_from_groups() on combined_read.load_groups()
(one query). No RDS needed.
"""
import random
import unittest

import pandas as pd
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool

from src.analytics.veron import combined_read, query_1, query_2, query_3

ANALYSES = {
    "payment-collect": (query_1, ["payment_method", "collect_type"]),
    "country-collect": (query_2, ["country_code", "collect_type"]),
    "payment-value": (query_3, ["payment_method", "value_band"]),
}
ROWS = 4000


def sample_rows(n=ROWS, seed=1519):
    rng = random.Random(seed)
    rows = []
    for _ in range(n):
        collect = rng.choice(["delivery", "pickup", "unknown", None])
        rows.append({
            "country_code": rng.choice(["MY", "PH", "PK", "TH", "BD"]),
            "payment_method": rng.choice(["payment on delivery", "credit card", "jazzcash wallet",
                                          "antfinancial bkash", None]),
            "collect_type": collect,
            "flag_collect_unknown": int(collect == "unknown"),
            "order_value": rng.choice([None, -1.0, 0.0, 1.99, 2.0, 4.99, 5.0, 9.99, 10.0, 19.99,
                                       20.0, 49.99, 50.0, 312.5]),
            "is_fraud": int(rng.random() < 0.15),
        })
    return pd.DataFrame(rows)


def comparable(summary, keys):
    """Sort rows and make counts whole numbers (MySQL/SQLite return them as different types)."""
    out = summary[keys + ["total_orders", "fraud_orders"]].copy()
    out[["total_orders", "fraud_orders"]] = out[["total_orders", "fraud_orders"]].astype("int64")
    return out.sort_values(keys).reset_index(drop=True)


class CombinedReadTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.engine = create_engine("sqlite://", poolclass=StaticPool)
        with cls.engine.begin() as conn:
            sample_rows().to_sql("labelled_orders", conn, index=False)
        cls.groups = combined_read.load_groups(cls.engine)

    @classmethod
    def tearDownClass(cls):
        cls.engine.dispose()

    def test_one_read_covers_every_row(self):
        self.assertEqual(int(self.groups["total_orders"].sum()), ROWS)
        self.assertEqual(self.groups["fraud_orders"].dtype.kind, "i")

    def test_each_analysis_matches_its_original_two_queries(self):
        for name, (module, keys) in ANALYSES.items():
            with self.subTest(analysis=name):
                old, old_total, old_excluded = module.load_summary(self.engine)
                new, new_total, new_excluded = module.summary_from_groups(self.groups)
                self.assertGreater(old_excluded, 0)          # the sample really has excluded rows
                self.assertEqual((new_total, new_excluded), (old_total, old_excluded))
                pd.testing.assert_frame_equal(comparable(new, keys), comparable(old, keys))

    def test_analysis_results_are_unchanged(self):
        """The rates, headline and decision built on top are identical too."""
        for name, (module, keys) in ANALYSES.items():
            with self.subTest(analysis=name):
                old = module.add_rates(comparable(module.load_summary(self.engine)[0], keys))
                new = module.add_rates(comparable(module.summary_from_groups(self.groups)[0], keys))
                self.assertEqual(module.headline(new), module.headline(old))


if __name__ == "__main__":
    unittest.main()

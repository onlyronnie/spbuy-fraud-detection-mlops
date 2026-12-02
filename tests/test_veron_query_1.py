"""PBI-40 (Veron): offline tests for query_1 with a small fake summary table (no RDS needed)."""
import tempfile
import unittest
from pathlib import Path

import pandas as pd

from src.analytics.veron.query_1 import add_rates, headline, plot, review_queue


def summary():
    """What load_summary() returns: one row per payment_method x collect_type, counts as floats
    (MySQL SUM comes back as DECIMAL -> float)."""
    return pd.DataFrame({
        "payment_method": ["card", "card", "wallet", "wallet", "cash", "cash"],
        "collect_type":   ["delivery", "pickup", "delivery", "pickup", "delivery", "pickup"],
        "total_orders":   [1000.0, 200.0, 500.0, 50.0, 2000.0, 300.0],
        "fraud_orders":   [50.0, 60.0, 100.0, 40.0, 100.0, 30.0],
    })


class AddRatesTests(unittest.TestCase):
    def test_counts_become_whole_numbers_and_rate_is_fraud_over_total(self):
        df = add_rates(summary())
        self.assertEqual(df["fraud_orders"].dtype.kind, "i")
        card_pickup = df[(df.payment_method == "card") & (df.collect_type == "pickup")].iloc[0]
        self.assertAlmostEqual(card_pickup["fraud_rate"], 0.30)

    def test_groups_under_100_orders_are_sparse(self):
        df = add_rates(summary())
        self.assertEqual(df.loc[df["is_sparse"], "total_orders"].tolist(), [50])

    def test_input_table_is_not_changed(self):
        original = summary()
        add_rates(original)
        self.assertEqual(original["fraud_orders"].dtype.kind, "f")
        self.assertNotIn("fraud_rate", original.columns)


class HeadlineTests(unittest.TestCase):
    def test_pickup_vs_delivery_rates_and_consistency(self):
        text = "\n".join(headline(add_rates(summary())))
        self.assertIn("pickup: 130/550 = 23.6%", text)
        self.assertIn("delivery: 250/3,500 = 7.1%", text)
        # wallet pickup is sparse, so only card and cash are compared; pickup is higher in both
        self.assertIn("Pickup higher than delivery in 2 of 2 methods", text)
        self.assertIn("Largest fraud volume: wallet / delivery = 100", text)

    def test_only_one_collect_type_does_not_crash(self):
        only_delivery = summary()[lambda d: d["collect_type"] == "delivery"]
        text = "\n".join(headline(add_rates(only_delivery)))
        self.assertIn("Pickup higher than delivery in 0 of 0 methods", text)


class ReviewQueueTests(unittest.TestCase):
    def test_groups_at_twice_the_overall_rate_riskiest_first(self):
        # overall 380/4,050 = 9.4% -> threshold 18.8%: card pickup 30% and wallet delivery 20%
        queue, lines = review_queue(add_rates(summary()))
        self.assertEqual(list(zip(queue.payment_method, queue.collect_type)),
                         [("card", "pickup"), ("wallet", "delivery")])
        self.assertIn("Queue: 700 orders, 160 fraud = 22.9% hit rate", "\n".join(lines))

    def test_sparse_group_never_enters_the_queue(self):
        queue, _ = review_queue(add_rates(summary()))
        self.assertFalse(((queue.payment_method == "wallet") & (queue.collect_type == "pickup")).any())

    def test_cap_keeps_riskiest_groups_and_reports_the_rest(self):
        queue, lines = review_queue(add_rates(summary()), cap=300)
        self.assertEqual(len(queue), 1)
        self.assertIn("left out by cap: 1", "\n".join(lines))
        self.assertIn("LEFT OUT (cap): wallet / delivery", "\n".join(lines))

    def test_nothing_qualifies_gives_an_empty_queue_not_an_error(self):
        flat = summary().assign(fraud_orders=lambda d: d["total_orders"] * 0.1)
        queue, lines = review_queue(add_rates(flat))
        self.assertTrue(queue.empty)
        self.assertIn("Queue: 0 orders, 0 fraud = 0.0% hit rate", "\n".join(lines))


class PlotTests(unittest.TestCase):
    def test_chart_is_saved_even_with_a_rate_above_85_percent(self):
        risky = summary().assign(fraud_orders=lambda d: d["total_orders"] * 0.95)
        with tempfile.TemporaryDirectory() as tmp:
            path = plot(add_rates(risky), Path(tmp) / "chart.png")
            self.assertGreater(Path(path).stat().st_size, 0)


if __name__ == "__main__":
    unittest.main()

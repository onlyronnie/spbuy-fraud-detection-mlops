"""PBI-42 (Veron): offline tests for query_3 with a fake summary table (no RDS needed).

Rows are a subset of the base-batch results (2026-11-24); credit card rows are complete.
"""
import tempfile
import unittest
from pathlib import Path

import pandas as pd

from src.analytics.veron.query_3 import add_rates, decision, headline, plot

ROWS = [
    ("adyen hpp molpay", "under 2", 50, 0), ("adyen hpp molpay", "2-5", 268, 12),
    ("adyen hpp molpay", "5-10", 354, 17), ("adyen hpp molpay", "10-20", 135, 3),
    ("adyen hpp molpay", "20-50", 30, 5),
    ("credit card", "under 2", 9999, 1500), ("credit card", "2-5", 31933, 2392),
    ("credit card", "5-10", 46565, 3034), ("credit card", "10-20", 20205, 1611),
    ("credit card", "20-50", 5074, 617), ("credit card", "50 and over", 463, 164),
    ("cybersource", "under 2", 6241, 65), ("cybersource", "2-5", 34577, 487),
    ("cybersource", "5-10", 64373, 1785), ("cybersource", "10-20", 23992, 936),
    ("cybersource", "20-50", 5895, 971), ("cybersource", "50 and over", 339, 204),
]


def summary(rows=ROWS):
    """What load_summary() returns; MySQL SUM comes back as DECIMAL -> float."""
    df = pd.DataFrame(rows, columns=["payment_method", "value_band", "total_orders", "fraud_orders"])
    return df.astype({"total_orders": float, "fraud_orders": float})


class AddRatesTests(unittest.TestCase):
    def test_bands_sort_by_value_not_alphabetically(self):
        df = add_rates(summary()).sort_values("value_band")
        self.assertEqual(df["value_band"].drop_duplicates().tolist(),
                         ["under 2", "2-5", "5-10", "10-20", "20-50", "50 and over"])

    def test_small_cells_are_sparse(self):
        df = add_rates(summary())
        self.assertEqual(sorted(df.loc[df["is_sparse"], "total_orders"]), [30, 50])


class HeadlineTests(unittest.TestCase):
    def test_band_totals_and_rising_methods(self):
        text = "\n".join(headline(add_rates(summary())))
        self.assertIn("50 and over: 368/802 = 45.9%", text)
        # credit card 15.0% -> 35.4% and cybersource 1.0% -> 60.2% rise; adyen 4.5% -> 2.2% does not
        self.assertIn("higher in the top band than the bottom band for 2 of 3 payment methods", text)
        self.assertIn("- cybersource / 50 and over: 60.2% (204/339)", text)


class DecisionTests(unittest.TestCase):
    def test_review_high_value_orders_and_watch_small_card_orders(self):
        text = "\n".join(decision(add_rates(summary())))
        self.assertIn("manually review every order of SGD 50 or more before fulfilment "
                      "(802 orders, 45.9% fraud", text)
        self.assertIn("credit card orders under 2 = 15.0% fraud vs 7.5% (2-5), 6.5% (5-10)", text)

    def test_no_high_value_orders_and_no_credit_card_does_not_crash(self):
        rows = [r for r in ROWS if r[1] != "50 and over" and r[0] != "credit card"]
        lines = decision(add_rates(summary(rows)))
        self.assertEqual(len(lines), 1)
        self.assertIn("nothing to review", lines[0])


class PlotTests(unittest.TestCase):
    def test_heatmap_saved_with_empty_and_sparse_cells(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = plot(add_rates(summary()), Path(tmp) / "heatmap.png")
            self.assertGreater(Path(path).stat().st_size, 0)


if __name__ == "__main__":
    unittest.main()

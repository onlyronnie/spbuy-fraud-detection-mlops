"""PBI-41 (Veron): offline tests for query_2 with a fake summary table (no RDS needed).

The numbers are the base-batch results from 2026-11-24, so the expected lines match the real run.
"""
import tempfile
import unittest
from pathlib import Path

import pandas as pd

from src.analytics.veron.query_2 import add_rates, decision, headline, plot

ROWS = [("BD", "pickup", 2939, 1812), ("BD", "delivery", 56619, 15621),
        ("MY", "pickup", 3663, 285), ("MY", "delivery", 356900, 13759),
        ("PH", "pickup", 2863, 373), ("PH", "delivery", 278343, 23451),
        ("PK", "pickup", 2380, 990), ("PK", "delivery", 182439, 44328),
        ("TH", "pickup", 229, 20), ("TH", "delivery", 63497, 3783)]


def summary(rows=ROWS):
    """What load_summary() returns; MySQL SUM comes back as DECIMAL -> float."""
    df = pd.DataFrame(rows, columns=["country_code", "collect_type", "total_orders", "fraud_orders"])
    return df.astype({"total_orders": float, "fraud_orders": float})


class AddRatesTests(unittest.TestCase):
    def test_riskiest_collect_type_flagged_once_per_country(self):
        df = add_rates(summary())
        top = df[df["is_top_in_country"]]
        self.assertEqual(sorted(top["country_code"]), ["BD", "MY", "PH", "PK", "TH"])
        self.assertTrue((top["collect_type"] == "pickup").all())

    def test_sparse_group_cannot_be_the_riskiest(self):
        rows = ROWS + [("SG", "pickup", 10, 9), ("SG", "delivery", 500, 50)]
        df = add_rates(summary(rows))
        sg_top = df[(df["country_code"] == "SG") & df["is_top_in_country"]]
        self.assertEqual(sg_top["collect_type"].tolist(), ["delivery"])


class HeadlineTests(unittest.TestCase):
    def test_lines_match_the_real_run(self):
        text = "\n".join(headline(add_rates(summary())))
        self.assertIn("Pickup is the riskiest collect type in 5 of 5 countries", text)
        self.assertIn("BD: pickup 61.7% vs delivery 27.6% (2.2x)", text)
        self.assertIn("Countries where even delivery is >= 22.0% (2x overall 11.0%): BD, PK", text)
        self.assertIn("Largest fraud volume: PK / delivery = 44,328 (42.5% of all fraud)", text)

    def test_only_one_collect_type_does_not_crash(self):
        only_delivery = summary()[lambda d: d["collect_type"] == "delivery"]
        text = "\n".join(headline(add_rates(only_delivery)))
        self.assertIn("Pickup is the riskiest collect type in 0 of 5 countries", text)


class DecisionTests(unittest.TestCase):
    def test_review_pickup_and_check_delivery_in_high_risk_countries(self):
        text = "\n".join(decision(add_rates(summary())))
        self.assertIn("manually review all pickup orders from BD, PK before handover "
                      "(5,319 orders, 52.7% fraud)", text)
        self.assertIn("stricter automated checks to delivery orders from BD, PK (239,058 orders", text)

    def test_no_high_risk_country_gives_a_clear_no_action_line(self):
        flat = summary().assign(fraud_orders=lambda d: d["total_orders"] * 0.1)
        self.assertIn("no country-specific review needed", decision(add_rates(flat))[0])


class PlotTests(unittest.TestCase):
    def test_heatmap_saved_when_a_country_has_no_pickup_orders(self):
        rows = [r for r in ROWS if not (r[0] == "TH" and r[1] == "pickup")]
        with tempfile.TemporaryDirectory() as tmp:
            path = plot(add_rates(summary(rows)), Path(tmp) / "heatmap.png")
            self.assertGreater(Path(path).stat().st_size, 0)


if __name__ == "__main__":
    unittest.main()

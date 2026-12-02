"""PBI-24 (Elan) tests: diagnosis tables and the per-country threshold estimate (synthetic data)."""

import sys
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts.diagnose_elan_v1 import per_country_threshold_estimate, segment_table  # noqa: E402


def scored(n=2000, seed=0):
    rng = np.random.default_rng(seed)
    country = rng.choice(["MY", "PK"], n)
    y = (rng.random(n) < np.where(country == "PK", 0.3, 0.05)).astype(int)
    score = np.clip(0.4 * y + 0.3 * (country == "PK") + rng.random(n) * 0.5, 0, 1)
    return pd.DataFrame({"country_code": country, "y": y, "score": score,
                         "flag": (score >= 0.6).astype(int), "fold": np.tile(np.arange(1, 6), n // 5)})


class DiagnosisTests(unittest.TestCase):
    def test_segment_counts_add_up(self):
        d = scored()
        rows = segment_table(d, "country_code")
        self.assertEqual(sum(r["orders"] for r in rows), len(d))
        self.assertEqual(sum(r["false_alarms"] for r in rows), int(((d.y == 0) & (d.flag == 1)).sum()))
        self.assertEqual(sum(r["missed_fraud"] for r in rows), int(((d.y == 1) & (d.flag == 0)).sum()))

    def test_per_country_estimate_scores_every_order_once_near_the_floor(self):
        d = scored()
        estimate = per_country_threshold_estimate(d, 0.6)
        total = sum(estimate[k] for k in ("true_positives", "false_positives",
                                          "false_negatives", "true_negatives"))
        self.assertEqual(total, len(d))
        self.assertEqual(estimate["true_positives"] + estimate["false_negatives"], int(d.y.sum()))
        self.assertAlmostEqual(estimate["recall"], 0.6, delta=0.05)


if __name__ == "__main__":
    unittest.main()

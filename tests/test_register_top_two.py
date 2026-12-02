"""Offline checks for scripts/register_top_two.py (PBI-22). No MLflow server or data needed.

    python -m unittest tests.test_register_top_two -v
"""

import unittest
from types import SimpleNamespace

import numpy as np
import pandas as pd

from scripts.register_top_two import CANDIDATES, Checks, as_flags, check_source, flags_from

APPROVED_MODELS = {"spbuy-fraud-elan-hgb": "m-c5b2efd31bf9463ea503842c92752abb",
                   "spbuy-fraud-shajesh-tree": "m-cfb311cebeb946cf967c13ac8d512e80"}


class FlagValidation(unittest.TestCase):
    def test_fractional_values_are_rejected_before_conversion(self):
        # Truncating to int would turn these scores into [0, 0, 1] and pass a flag check.
        with self.assertRaises(ValueError):
            as_flags([0.2, 0.9, 1.2])

    def test_valid_flags_are_accepted(self):
        self.assertEqual(as_flags([0, 0, 1]), [0, 0, 1])
        self.assertEqual(as_flags([0.0, 1.0]), [0, 1])
        self.assertEqual(as_flags([True, False]), [1, 0])
        self.assertEqual(as_flags(np.array([0, 1, 1], dtype=np.int64).tolist()), [0, 1, 1])

    def test_nan_text_and_none_are_rejected(self):
        for bad in ([float("nan")], ["1"], [None], [2]):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                as_flags(bad)

    def test_owner_expected_flags_are_valid(self):
        for c in CANDIDATES:
            self.assertEqual(as_flags(c["expected_flags"]), c["expected_flags"])


class TabularOutput(unittest.TestCase):
    def test_flag_column_is_required(self):
        with self.assertRaises(ValueError):
            flags_from(pd.DataFrame({"fraud_score": [0.1, 0.9]}))

    def test_flag_column_is_used_not_the_score(self):
        out = pd.DataFrame({"fraud_score": [0.1, 0.9], "flag_for_review": [0, 1]})
        self.assertEqual(flags_from(out), [0, 1])

    def test_array_output_is_returned_raw(self):
        self.assertEqual(flags_from(np.array([0.2, 0.9])), [0.2, 0.9])


def fake_client(candidate, logged_model_id):
    run = SimpleNamespace(
        info=SimpleNamespace(status="FINISHED", experiment_id="1"),
        data=SimpleNamespace(tags={"student_id": candidate["student"]},
                             metrics={candidate["metric_keys"]["precision"]: candidate["precision"],
                                      candidate["metric_keys"]["recall"]: candidate["recall"]}))
    return SimpleNamespace(get_run=lambda run_id: run,
                           search_logged_models=lambda **kwargs: [SimpleNamespace(model_id=logged_model_id)])


class PinnedLoggedModels(unittest.TestCase):
    def test_candidates_pin_the_approved_logged_models(self):
        self.assertEqual({c["name"]: c["logged_model_id"] for c in CANDIDATES}, APPROVED_MODELS)

    def test_a_different_logged_model_on_the_right_run_is_refused(self):
        for c in CANDIDATES:
            with self.subTest(candidate=c["candidate"]):
                checks = Checks()
                self.assertIsNone(check_source(fake_client(c, "m-not-the-approved-one"), c, checks))
                self.assertFalse(checks.passed)

    def test_the_approved_logged_model_is_accepted(self):
        for c in CANDIDATES:
            with self.subTest(candidate=c["candidate"]):
                checks = Checks()
                self.assertEqual(check_source(fake_client(c, c["logged_model_id"]), c, checks),
                                 c["logged_model_id"])
                self.assertTrue(checks.passed)


if __name__ == "__main__":
    unittest.main()

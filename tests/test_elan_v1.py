"""PBI-19 (Elan) tests: V1 contract behaviour, training-only threshold and reproducibility.

Synthetic orders only (no RDS, .env or real data needed).
"""

import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import joblib
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.ml.models.elan_v1 import (choose_threshold, highest_threshold_for_recall,  # noqa: E402
                                   out_of_fold_scores, train)
from src.ml.training_contract import TrainingRequest, validate_result  # noqa: E402

APPROVED = {"status": "approved", "selection_reference": "base_selection_val_v1",
            "minimum_recall": 0.6, "group_by_customer": True, "cv_folds": 5,
            "approval_links": {name: f"https://github.com/example/test/issues/1#{name}"
                               for name in ("shajesh", "veron", "elan", "titus")}}


def orders(start, count, seed):
    """Fraud is more likely for pickup + high value, so a model can learn something."""
    rng = np.random.default_rng(seed)
    value = rng.gamma(2.0, 8.0, count)
    collect = rng.choice(["delivery", "pickup"], count, p=[0.7, 0.3])
    risk = 0.05 + 0.35 * (collect == "pickup") + 0.25 * (value > 25)
    return pd.DataFrame({
        "country_code": rng.choice(["MY", "PH", "TH"], count),
        "order_id": [f"o{i}" for i in range(start, start + count)],
        "customer_id": [f"c{i // 2}" for i in range(start, start + count)],   # 2 orders per customer
        "order_value": value.round(2),
        "num_items_ordered": rng.integers(1, 6, count).astype(float),
        "payment_method": rng.choice(["card", "cash", "wallet"], count),
        "collect_type": collect,
        "is_fraud": (rng.random(count) < risk).astype(int),
    })


def request(folder, seed=42, **change):
    values = dict(student_id="elan", model_version="elan-hgb-v1", train=orders(0, 1500, 1),
                  selection=orders(10_000, 500, 2), evaluation_config=dict(APPROVED), seed=seed,
                  dataset_version="synthetic-test", artifact_dir=Path(folder))
    values.update(change)
    return TrainingRequest(**values)


class ThresholdRuleTests(unittest.TestCase):
    def test_highest_threshold_reaches_the_floor_exactly(self):
        labels = np.array([1, 1, 1, 1, 1, 0, 0])
        scores = np.array([.9, .8, .7, .6, .5, .85, .1])
        t = highest_threshold_for_recall(labels, scores, 0.6)
        self.assertEqual(t, 0.7)
        self.assertEqual(((scores >= t) & (labels == 1)).sum() / 5, 0.6)

    def test_lowest_fold_threshold_makes_every_fold_reach_the_floor(self):
        rng = np.random.default_rng(0)
        labels = rng.integers(0, 2, 400)
        scores = np.clip(labels * 0.3 + rng.random(400) * 0.7, 0, 1)
        folds = np.repeat([1, 2, 3, 4], 100)
        threshold, per_fold = choose_threshold(labels, scores, folds, 0.6)
        self.assertEqual(threshold, min(f["threshold"] for f in per_fold))
        for f in per_fold:
            self.assertGreaterEqual(f["recall_at_chosen"], 0.6)

    def test_folds_never_split_a_customer(self):
        frame = orders(0, 600, 3)
        _, fold_of_row = out_of_fold_scores(frame, seed=42)
        per_customer = pd.Series(fold_of_row).groupby(
            (frame.country_code + "|" + frame.customer_id).to_numpy()).nunique()
        self.assertEqual(per_customer.max(), 1)


class TrainContractTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_success_result_follows_the_contract(self):
        result = train(request(self.folder))
        validate_result(result)
        self.assertEqual(result["status"], "success")
        self.assertFalse(result["demonstration"])
        self.assertTrue(Path(result["artifact"]["path"]).is_file())
        self.assertTrue((self.folder / "elan_v1_metadata.json").is_file())
        m = result["metrics"]
        self.assertEqual(m["true_positives"] + m["false_negatives"] + m["false_positives"]
                         + m["true_negatives"], 500)

    def test_saved_model_reloads_and_predicts_the_same(self):
        result = train(request(self.folder))
        model = joblib.load(result["artifact"]["path"])
        selection = orders(10_000, 500, 2)
        flags = model.predict(selection)
        tp = int(((flags == 1) & (selection.is_fraud == 1)).sum())
        self.assertEqual(tp, result["metrics"]["true_positives"])
        self.assertEqual(model.threshold, result["threshold"])

    def test_same_seed_gives_the_same_result(self):
        with tempfile.TemporaryDirectory() as other:
            first, second = train(request(self.folder)), train(request(Path(other)))
        self.assertEqual(first["metrics"], second["metrics"])
        self.assertEqual(first["threshold"], second["threshold"])

    def test_unseen_category_in_selection_does_not_crash(self):
        selection = orders(10_000, 500, 2)
        selection.loc[:20, "payment_method"] = "brand-new-wallet"
        result = train(request(self.folder, selection=selection))
        self.assertEqual(result["status"], "success")

    def test_overlapping_customers_are_rejected_with_a_code(self):
        selection = orders(10_000, 500, 2)
        selection.loc[0, ["country_code", "customer_id"]] = ["MY", "c1"]
        train_frame = orders(0, 1500, 1)
        train_frame.loc[2, "country_code"] = "MY"
        result = train(request(self.folder, train=train_frame, selection=selection))
        self.assertEqual(result["status"], "failure")
        self.assertEqual(result["error"]["code"], "INVALID_REQUEST")
        self.assertIsNone(result["artifact"])
        self.assertEqual(list(self.folder.iterdir()), [], "no model file on failure")

    def test_any_training_error_becomes_a_structured_failure(self):
        for error in (TypeError("bad type"), KeyError("column"), RuntimeError("boom")):
            with self.subTest(error=type(error).__name__), \
                    mock.patch("src.ml.models.elan_v1.out_of_fold_scores", side_effect=error):
                result = train(request(self.folder))
                validate_result(result)
                self.assertEqual(result["error"], {"code": "TRAINING_FAILED"})
                self.assertIsNone(result["artifact"])

    def test_unapproved_protocol_is_rejected(self):
        config = dict(APPROVED, status="proposed")
        result = train(request(self.folder, evaluation_config=config))
        self.assertEqual(result["error"]["code"], "INVALID_REQUEST")


if __name__ == "__main__":
    unittest.main()

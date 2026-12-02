"""PBI-25 (Veron): V2 = V1 logistic regression + country combinations, behind the PBI-33a contract.

Uses the synthetic practice_perf batch (PBI-47) split by the PBI-18 customer hash, like test_veron_v1.
The approval links in CONFIG are test placeholders, not real approvals. No RDS, MLflow or network.
"""
import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import joblib
import numpy as np
import pandas as pd

from src.data.clean import clean_batch, load_batch
from src.data.join import join_labelled_orders
from src.ml.features import FEATURE_COLUMNS, build_features
from src.ml.models import veron_v1 as v1
from src.ml.models.veron_v2 import (ARTIFACT_NAME, CROSS_INPUTS, MODEL_VERSION, VALUE_GROUPS,
                                    CountryCrosses, build_pipeline, choose_c, fold_threshold,
                                    main, train, worst_fold_threshold)
from src.ml.splits import candidate_references
from src.ml.training_contract import TrainingRequest, validate_result

BATCHES = Path(__file__).resolve().parent / "fixtures" / "batches"
IDENTITY = ["country_code", "order_id", "customer_id"]
CONFIG = {"status": "approved", "protocol_version": "test", "selection_reference": "base_selection_val_v1",
          "minimum_recall": 0.6, "group_by_customer": True, "cv_folds": 5, "seed": 42,
          "approval_links": {name: "https://github.com/example/test-only"
                             for name in ("shajesh", "veron", "elan", "titus")}}


def practice_split():
    cleaned = clean_batch(load_batch(BATCHES, "practice_perf"))
    labelled = join_labelled_orders(cleaned.customers, cleaned.orders, cleaned.labels).data
    refs = candidate_references(labelled)
    parts = {split: labelled.merge(refs.loc[refs["split"].eq(split), IDENTITY], on=IDENTITY)
             for split in refs["split"].unique()}
    return labelled, refs, parts


LABELLED, REFS, PARTS = practice_split()


class V2Tests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp())

    def tearDown(self):
        shutil.rmtree(self.folder)

    def request(self, name="run", train=None, selection=None, config=None):
        return TrainingRequest("veron", MODEL_VERSION,
                               PARTS["base_train_v1"] if train is None else train,
                               PARTS["base_selection_val_v1"] if selection is None else selection,
                               CONFIG if config is None else config, 42, "test-practice-perf",
                               self.folder / name)

    def test_success_result_follows_the_contract_and_the_artifact_reloads(self):
        result = train(self.request())
        validate_result(result)
        path = Path(result["artifact"]["path"])
        self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), result["artifact"]["sha256"])
        pipeline = joblib.load(path)                      # our own artifact, created in this test
        x = build_features(PARTS["base_selection_val_v1"])[list(FEATURE_COLUMNS)]
        flagged = pipeline.predict_proba(x)[:, 1] >= result["details"]["threshold"]
        self.assertEqual(int(flagged.sum()),
                         result["metrics"]["true_positives"] + result["metrics"]["false_positives"])

    def test_saved_model_predict_uses_the_reported_threshold_not_0_5(self):
        result = train(self.request())
        model = joblib.load(result["artifact"]["path"])     # our own artifact, created in this test
        self.assertIsInstance(model, v1.ThresholdedModel)
        self.assertEqual(model.threshold, result["details"]["threshold"])
        x = build_features(PARTS["base_selection_val_v1"])[list(FEATURE_COLUMNS)]
        np.testing.assert_array_equal(model.predict(x),
                                      (model.predict_proba(x)[:, 1] >= model.threshold).astype(int))
        self.assertEqual(int(model.predict(x).sum()),
                         result["metrics"]["true_positives"] + result["metrics"]["false_positives"])

    def test_every_training_fold_reaches_the_recall_floor(self):
        details = train(self.request())["details"]
        self.assertEqual(len(details["cv_fold_recalls"]), CONFIG["cv_folds"])
        self.assertGreaterEqual(min(details["cv_fold_recalls"]), CONFIG["minimum_recall"])
        self.assertEqual(details["threshold"], min(details["fold_thresholds"]))
        self.assertTrue(details["converged"])

    def test_v1_preprocessing_is_reused_and_only_one_branch_is_added(self):
        def branches(pipeline):
            return [(name, list(columns)) for name, _, columns in pipeline.named_steps["prepare"].transformers]
        self.assertEqual(branches(build_pipeline(42))[:3], branches(v1.build_pipeline(42)))
        self.assertEqual(branches(build_pipeline(42))[3], ("crosses", CROSS_INPUTS))

    def test_value_groups_and_combinations_come_from_training_only(self):
        selection = PARTS["base_selection_val_v1"].copy()
        selection.loc[selection.index[:20], "payment_method"] = "never_seen_wallet"
        selection.loc[selection.index[:20], "order_value"] = 10 ** 9
        result = train(self.request(selection=selection))
        self.assertEqual(result["status"], "success")
        crosses = joblib.load(result["artifact"]["path"]).named_steps["prepare"].named_transformers_["crosses"]
        train_values = build_features(PARTS["base_train_v1"])["log_order_value"].dropna()
        expected = np.unique(np.quantile(train_values, np.linspace(0, 1, VALUE_GROUPS + 1)[1:-1]))
        np.testing.assert_allclose(crosses.named_steps["combine"].value_edges_, expected)
        learned = set(crosses.named_steps["encode"].categories_[0])
        self.assertFalse(any("never_seen_wallet" in label for label in learned))

    def test_same_request_gives_the_same_model_results(self):
        first = train(self.request("a"))
        second = train(self.request("b"))
        self.assertEqual(first["metrics"], second["metrics"])
        self.assertEqual(first["details"]["threshold"], second["details"]["threshold"])

    def test_customer_in_both_partitions_is_rejected_without_an_artifact(self):
        leaked = PARTS["base_selection_val_v1"].copy()
        leaked.loc[leaked.index[0], ["country_code", "customer_id"]] = \
            PARTS["base_train_v1"].loc[PARTS["base_train_v1"].index[0], ["country_code", "customer_id"]].to_numpy()
        result = train(self.request(selection=leaked))
        self.assertEqual(result["error"], {"code": "INVALID_REQUEST"})
        self.assertFalse((self.folder / "run").exists())

    def test_rerun_never_overwrites_an_existing_artifact(self):
        self.assertEqual(train(self.request())["status"], "success")
        before = (self.folder / "run" / ARTIFACT_NAME).read_bytes()
        self.assertEqual(train(self.request())["error"], {"code": "ARTIFACT_EXISTS"})
        self.assertEqual((self.folder / "run" / ARTIFACT_NAME).read_bytes(), before)


class BuildingBlockTests(unittest.TestCase):
    def test_fold_threshold_is_the_highest_score_that_keeps_the_floor(self):
        y = np.array([1, 1, 1, 1, 1, 0, 0, 0])
        scores = np.array([0.9, 0.8, 0.7, 0.6, 0.5, 0.95, 0.65, 0.1])
        threshold = fold_threshold(y, scores, 0.6)          # 3 of the 5 fraud orders must be caught
        self.assertEqual(threshold, 0.7)
        self.assertGreaterEqual(((scores >= threshold) & (y == 1)).sum() / 5, 0.6)
        self.assertLess(((scores >= 0.75) & (y == 1)).sum() / 5, 0.6)

    def test_worst_fold_threshold_takes_the_lowest_fold(self):
        y = np.array([1, 1, 0, 1, 1, 0])
        scores = np.array([0.9, 0.8, 0.1, 0.4, 0.3, 0.2])
        threshold, per_fold = worst_fold_threshold(y, scores, np.array([0, 0, 0, 1, 1, 1]), 0.5)
        self.assertEqual(per_fold, [0.9, 0.4])
        self.assertEqual(threshold, 0.4)

    def test_country_crosses_label_missing_values(self):
        frame = pd.DataFrame({"log_order_value": [0.5, 1.5, np.nan, 3.0],
                              "payment_method": ["card", np.nan, "card", "cash"],
                              "country_code": ["MY", "PH", "TH", np.nan]})
        out = CountryCrosses(value_groups=2).fit(frame).transform(frame)
        self.assertEqual(list(out["country_x_payment"]), ["MY|card", "PH|missing", "TH|card", "missing|cash"])
        self.assertEqual(out.loc[2, "country_x_value"], "TH|missing")

    def test_choose_c_picks_from_the_grid_with_every_fold_at_the_floor(self):
        chosen, rows = choose_c(PARTS["base_train_v1"], CONFIG, 42, grid=(0.1, 1.0))
        self.assertEqual([row["C"] for row in rows], [0.1, 1.0])
        self.assertEqual(chosen, max(rows, key=lambda row: (row["cv_precision"], -row["C"]))["C"])
        for row in rows:
            self.assertGreaterEqual(min(row["fold_recalls"]), CONFIG["minimum_recall"])


class RunnerTests(unittest.TestCase):
    """The CLI checks the approved hashes like V1; choose-c never needs the selection file."""

    def setUp(self):
        self.folder = Path(tempfile.mkdtemp())
        self.data = self.folder / "raw"
        self.refs = self.folder / "refs"
        self.data.mkdir()
        self.refs.mkdir()
        for name in ("customers", "orders", "labels"):
            shutil.copy(BATCHES / f"{name}_practice_perf.csv", self.data / f"{name}_base.csv")
        files = {}
        for split in ("base_train_v1", "base_selection_val_v1"):      # no final-test file at all
            path = self.refs / f"candidate_{split}.csv"
            REFS.loc[REFS["split"].eq(split)].to_csv(path, index=False, lineterminator="\n")
            files[path.name] = hashlib.sha256(path.read_bytes()).hexdigest()
        self.config = self.folder / "model_evaluation.json"
        self.config.write_text(json.dumps({**CONFIG, "dataset_version": v1.base_dataset_version(self.data),
                                           "reference_files": files}))

    def tearDown(self):
        shutil.rmtree(self.folder)

    def test_choose_c_never_needs_the_selection_file(self):
        (self.refs / "candidate_base_selection_val_v1.csv").unlink()
        output = self.folder / "c_search.json"
        code = main(["choose-c", "--data-dir", str(self.data), "--reference-dir", str(self.refs),
                     "--config", str(self.config), "--output", str(output)])
        self.assertEqual(code, 0)
        saved = json.loads(output.read_text())
        self.assertIn(saved["chosen_C"], saved["grid"])
        self.assertFalse(saved["selection_split_used"])
        self.assertEqual(saved["train_rows"], len(PARTS["base_train_v1"]))

    def test_cli_trains_from_the_reference_files_and_saves_the_result(self):
        code = main(["train", "--data-dir", str(self.data), "--reference-dir", str(self.refs),
                     "--artifact-dir", str(self.folder / "run1"), "--config", str(self.config),
                     "--c-evidence", str(self.folder / "no_search_yet.json")])
        self.assertEqual(code, 0)
        saved = json.loads((self.folder / "run1" / "result.json").read_text())
        self.assertEqual(saved["model_version"], MODEL_VERSION)
        self.assertEqual(saved["details"]["train_rows"], len(PARTS["base_train_v1"]))
        self.assertEqual(saved["metrics"]["support_total"], len(PARTS["base_selection_val_v1"]))


    def test_model_trained_from_the_command_line_loads_in_another_program(self):
        """`python -m` runs the file as __main__; the saved model must still name the real module."""
        root = Path(__file__).resolve().parents[1]
        completed = subprocess.run(
            [sys.executable, "-m", "src.ml.models.veron_v2", "train", "--data-dir", str(self.data),
             "--reference-dir", str(self.refs), "--artifact-dir", str(self.folder / "cli"),
             "--config", str(self.config), "--c-evidence", str(self.folder / "no_search_yet.json")],
            cwd=root, capture_output=True, text=True)
        self.assertEqual(completed.returncode, 0, completed.stderr[-2000:])
        pipeline = joblib.load(self.folder / "cli" / ARTIFACT_NAME)    # our own artifact
        self.assertEqual(type(pipeline).__module__, "src.ml.models.veron_v1")
        self.assertEqual(type(pipeline).__name__, "ThresholdedModel")
        step = pipeline.named_steps["prepare"].named_transformers_["crosses"].named_steps["combine"]
        self.assertEqual(type(step).__module__, "src.ml.models.veron_v2")
        self.assertEqual(type(step).__name__, "CountryCrosses")


if __name__ == "__main__":
    unittest.main()

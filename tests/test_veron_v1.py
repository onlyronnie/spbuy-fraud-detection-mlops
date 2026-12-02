"""PBI-19 (Veron): V1 logistic regression behind the PBI-33a contract.

Uses the synthetic practice_perf batch (PBI-47) split by the PBI-18 customer hash.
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

from src.data.clean import clean_batch, load_batch
from src.data.join import join_labelled_orders
from src.ml.features import FEATURE_COLUMNS, build_features
from src.ml.models.veron_v1 import (ARTIFACT_NAME, MODEL_VERSION, ThresholdedModel, base_dataset_version,
                                    build_request, main, train)
from src.ml.splits import candidate_references
from src.ml.training_contract import ContractError, TrainingRequest, validate_result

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


class V1Tests(unittest.TestCase):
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
        self.assertIsInstance(model, ThresholdedModel)
        self.assertEqual(model.threshold, result["details"]["threshold"])
        x = build_features(PARTS["base_selection_val_v1"])[list(FEATURE_COLUMNS)]
        expected = (model.predict_proba(x)[:, 1] >= result["details"]["threshold"]).astype(int)
        np.testing.assert_array_equal(model.predict(x), expected)
        self.assertEqual(int(model.predict(x).sum()),
                         result["metrics"]["true_positives"] + result["metrics"]["false_positives"])

    def test_threshold_meets_the_floor_on_training_folds(self):
        details = train(self.request())["details"]
        self.assertGreaterEqual(details["cv_recall"], CONFIG["minimum_recall"])
        self.assertTrue(details["converged"])

    def test_same_request_gives_the_same_model_results(self):
        first = train(self.request("a"))
        second = train(self.request("b"))
        self.assertEqual(first["metrics"], second["metrics"])
        self.assertEqual(first["details"]["threshold"], second["details"]["threshold"])

    def test_categories_and_medians_come_from_training_only(self):
        selection = PARTS["base_selection_val_v1"].copy()
        selection.loc[selection.index[:20], "payment_method"] = "never_seen_wallet"
        selection.loc[selection.index[:20], "order_value"] = 10 ** 9
        result = train(self.request(selection=selection))
        self.assertEqual(result["status"], "success")
        prepare = joblib.load(result["artifact"]["path"]).named_steps["prepare"]
        encoder = prepare.named_transformers_["categories"].named_steps["encode"]
        payment = list(encoder.categories_[0])
        self.assertNotIn("never_seen_wallet", payment)
        self.assertEqual(set(payment) - {"missing"},
                         set(build_features(PARTS["base_train_v1"])["payment_method"].dropna()))
        median = prepare.named_transformers_["amount"].named_steps["impute"].statistics_[0]
        expected = np.nanmedian(build_features(PARTS["base_train_v1"])["log_order_value"])
        self.assertAlmostEqual(median, expected)

    def test_customer_in_both_partitions_is_rejected_without_an_artifact(self):
        leaked = PARTS["base_selection_val_v1"].copy()
        leaked.loc[leaked.index[0], ["country_code", "customer_id"]] = \
            PARTS["base_train_v1"].loc[PARTS["base_train_v1"].index[0], ["country_code", "customer_id"]].to_numpy()
        result = train(self.request(selection=leaked))
        self.assertEqual(result["error"], {"code": "INVALID_REQUEST"})
        self.assertFalse((self.folder / "run").exists())

    def test_unapproved_protocol_is_rejected(self):
        result = train(self.request(config={**CONFIG, "status": "proposed_not_approved"}))
        self.assertEqual(result["error"], {"code": "INVALID_REQUEST"})

    def test_rerun_never_overwrites_an_existing_artifact(self):
        self.assertEqual(train(self.request())["status"], "success")
        before = (self.folder / "run" / ARTIFACT_NAME).read_bytes()
        self.assertEqual(train(self.request())["error"], {"code": "ARTIFACT_EXISTS"})
        self.assertEqual((self.folder / "run" / ARTIFACT_NAME).read_bytes(), before)


class RunnerTests(unittest.TestCase):
    """build_request() checks the approved hashes and never needs the final-test file."""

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
        self.config.write_text(json.dumps({**CONFIG, "dataset_version": base_dataset_version(self.data),
                                           "reference_files": files}))

    def tearDown(self):
        shutil.rmtree(self.folder)

    def test_cli_trains_from_the_reference_files_and_saves_the_result(self):
        code = main(["--data-dir", str(self.data), "--reference-dir", str(self.refs),
                     "--artifact-dir", str(self.folder / "run1"), "--config", str(self.config)])
        self.assertEqual(code, 0)
        saved = json.loads((self.folder / "run1" / "result.json").read_text())
        self.assertEqual(saved["details"]["train_rows"], len(PARTS["base_train_v1"]))
        self.assertEqual(saved["metrics"]["support_total"], len(PARTS["base_selection_val_v1"]))

    def test_changed_reference_file_is_refused(self):
        path = self.refs / "candidate_base_selection_val_v1.csv"
        path.write_text(path.read_text() + "MY,extra,extra,base_selection_val_v1\n")
        with self.assertRaises(ContractError):
            build_request(self.data, self.refs, self.folder / "run1", self.config)

    def test_changed_base_data_is_refused(self):
        with open(self.data / "orders_base.csv", "a") as handle:
            handle.write("\n")
        with self.assertRaises(ContractError):
            build_request(self.data, self.refs, self.folder / "run1", self.config)


    def test_model_trained_from_the_command_line_loads_in_another_program(self):
        """`python -m` runs the file as __main__; the saved file must still name the real module."""
        root = Path(__file__).resolve().parents[1]
        completed = subprocess.run(
            [sys.executable, "-m", "src.ml.models.veron_v1", "--data-dir", str(self.data),
             "--reference-dir", str(self.refs), "--artifact-dir", str(self.folder / "cli"),
             "--config", str(self.config)], cwd=root, capture_output=True, text=True)
        self.assertEqual(completed.returncode, 0, completed.stderr[-2000:])
        model = joblib.load(self.folder / "cli" / ARTIFACT_NAME)     # our own artifact
        self.assertEqual(type(model).__module__, "src.ml.models.veron_v1")
        self.assertEqual(type(model).__name__, "ThresholdedModel")


if __name__ == "__main__":
    unittest.main()

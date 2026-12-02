"""PBI-19 / PBI-25 (Titus): V1 and V2 behaviour on synthetic data. No .env, data files or MLflow needed."""

import tempfile
import unittest
from pathlib import Path

import joblib
import numpy as np
import pandas as pd

from src.ml.features import build_features
from src.ml.models import titus_v1, titus_v2
from src.ml.models.titus_model import ThresholdedModel
from src.ml.runner import load_manifest, run_manifest
from src.ml.training_contract import TrainingRequest
from tests.test_elan_v1 import request as elan_request


def frame(prefix, rows=600, seed=0):
    rng = np.random.RandomState(seed)
    fraud = (rng.rand(rows) < 0.25).astype(int)
    return pd.DataFrame({
        "country_code": rng.choice(["MY", "PK"], rows),
        "order_id": [f"{prefix}-o{i}" for i in range(rows)],
        "customer_id": [f"{prefix}-c{i % 200}" for i in range(rows)],
        "order_value": rng.gamma(2, 4, rows) + 5 * fraud,
        "num_items_ordered": rng.randint(1, 5, rows).astype(float),
        "payment_method": rng.choice(["card", "cash"], rows),
        "collect_type": rng.choice(["delivery", "pickup"], rows),
        "is_fraud": fraud,
    })


def request(folder, **changes):
    config = {"minimum_recall": 0.6, "cv_folds": 3, "group_by_customer": True}
    values = dict(student_id="titus", model_version=titus_v1.MODEL_VERSION, train=frame("t"),
                  selection=frame("s", 300, 1), evaluation_config=config, seed=42,
                  dataset_version="synthetic", artifact_dir=Path(folder), demonstration=True)
    return TrainingRequest(**{**values, **changes})


class TitusV1Tests(unittest.TestCase):
    def test_success_saves_a_loadable_model(self):
        with tempfile.TemporaryDirectory() as folder:
            result = titus_v1.train(request(folder))
            self.assertEqual(result["status"], "success")
            model = joblib.load(result["artifact"]["path"])
            self.assertIsInstance(model, ThresholdedModel)       # the artifact is the model, not a dict
            flags = model.predict(build_features(frame("s", 300, 1)))
            metrics = result["metrics"]
            self.assertEqual(int(flags.sum()), metrics["true_positives"] + metrics["false_positives"])
            self.assertEqual(model.threshold, result["threshold"])

    def test_same_inputs_give_same_result(self):
        with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
            first, second = titus_v1.train(request(a)), titus_v1.train(request(b))
            self.assertEqual(first["metrics"], second["metrics"])
            self.assertEqual(first["threshold"], second["threshold"])

    def test_threshold_comes_from_training_only(self):
        other = frame("s", 300, 7)
        with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
            self.assertEqual(titus_v1.train(request(a))["threshold"],
                             titus_v1.train(request(b, selection=other))["threshold"])

    def test_threshold_reaches_target_recall(self):
        labels = np.array([1, 1, 1, 1, 0])
        scores = np.array([0.9, 0.8, 0.4, 0.2, 0.5])
        self.assertEqual(titus_v1.threshold_for_recall(labels, scores, 0.61), 0.4)

    def test_existing_artifact_is_not_overwritten(self):
        with tempfile.TemporaryDirectory() as folder:
            titus_v1.train(request(folder))
            self.assertEqual(titus_v1.train(request(folder))["error"]["code"], "ARTIFACT_EXISTS")

    def test_overlapping_partitions_are_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            result = titus_v1.train(request(folder, selection=frame("t")))
            self.assertEqual(result["error"]["code"], "INVALID_REQUEST")


class TitusV2Tests(unittest.TestCase):
    def test_v2_saves_five_networks_and_is_reproducible(self):
        with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
            changes = {"model_version": titus_v2.MODEL_VERSION}
            first = titus_v2.train(request(a, **changes))
            second = titus_v2.train(request(b, **changes))
            self.assertEqual(first["status"], "success")
            self.assertEqual(first["metrics"], second["metrics"])
            model = joblib.load(first["artifact"]["path"])
            self.assertEqual(len(model.pipeline.named_steps["model"].estimators_), 5)
            flags = model.predict(build_features(frame("s", 300, 1)))
            self.assertEqual(int(flags.sum()),
                             first["metrics"]["true_positives"] + first["metrics"]["false_positives"])


class TitusWorkerBudgetTests(unittest.TestCase):
    """V2 runs serially unless the caller gives an explicit worker budget; the budget never changes the result."""

    def run_v2(self, **config):
        with tempfile.TemporaryDirectory() as folder:
            req = request(folder, model_version=titus_v2.MODEL_VERSION)
            req.evaluation_config.update(config)
            return titus_v2.train(req)

    def test_default_is_serial_and_budget_gives_the_same_result(self):
        serial = self.run_v2()
        budget = self.run_v2(model_workers=2)
        self.assertEqual(serial["status"], "success")
        self.assertEqual(budget["status"], "success")
        self.assertEqual(serial["metrics"], budget["metrics"])
        self.assertAlmostEqual(serial["threshold"], budget["threshold"], places=12)

    def test_invalid_budget_is_rejected(self):
        for bad in (0, -1, 2.5, True, "2"):
            with self.subTest(bad=bad):
                result = self.run_v2(model_workers=bad)
                self.assertEqual(result["status"], "failure")


class TitusThroughRunnerTests(unittest.TestCase):
    """The shared runner reloads each artifact and needs a predict() that keeps the threshold."""

    def test_both_models_pass_the_shared_runner_and_reload_with_the_threshold(self):
        manifest = load_manifest(Path("config/model_tasks.yaml"))
        titus = {task["id"]: task for task in manifest["tasks"] if task["student_id"] == "titus"}
        self.assertEqual(titus["titus-v1"]["entrypoint"], "src.ml.models.titus_v1:train")
        self.assertEqual(titus["titus-v2"]["entrypoint"], "src.ml.models.titus_v2:train")
        # Keep this test independent of other students' models: their slots stay unavailable.
        for task in manifest["tasks"]:
            if task["student_id"] != "titus":
                task.update(model_version=f"fixture-{task['stage']}", entrypoint="src.ml.models.absent:train")
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder) / "run"
            template = elan_request(output)           # the shared non-demonstration fixture Elan's test uses
            report = run_manifest(manifest, template, output)
            outcomes = {task["task_id"]: task["result"] for task in report["tasks"]}
            for task_id in ("titus-v1", "titus-v2"):
                result = outcomes[task_id]
                self.assertEqual(result["status"], "success", task_id)      # runner reloaded and checked it
                model = joblib.load(result["artifact"]["path"])
                flags = model.predict(build_features(template.selection))
                metrics = result["metrics"]
                self.assertEqual(int(flags.sum()), metrics["true_positives"] + metrics["false_positives"])
                self.assertEqual(model.threshold, result["threshold"])


if __name__ == "__main__":
    unittest.main()

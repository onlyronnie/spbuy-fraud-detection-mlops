"""PBI-23 (#173): champion promotion on a throwaway local MLflow registry (never the shared one)."""

import tempfile
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

try:
    import mlflow
    from mlflow.tracking import MlflowClient
except ImportError:
    mlflow = None

from src.ml.champion import PROBE_ORDERS, PromotionError, flags_from, pointer_markdown, promote

if mlflow is not None:
    class ThresholdModel(mlflow.pyfunc.PythonModel):
        """Flags orders above a value cut-off, like a model with its threshold inside predict()."""
        def __init__(self, cut):
            self.cut = cut

        def predict(self, context, model_input, params=None):
            values = pd.DataFrame(model_input)["order_value"].to_numpy()
            return pd.DataFrame({"fraud_score": values / 200,
                                 "flag_for_review": (values >= self.cut).astype(int)})

    class ScoreOnlyModel(mlflow.pyfunc.PythonModel):
        """The #364 bug shape: returns scores, so the threshold is not applied."""
        def predict(self, context, model_input, params=None):
            return pd.DataFrame(model_input)["order_value"].to_numpy() / 200


@unittest.skipIf(mlflow is None, "mlflow not installed")
class ChampionTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        root = Path(self.folder.name)
        self.old_uri = mlflow.get_tracking_uri()
        mlflow.set_tracking_uri(f"sqlite:///{(root / 'mlflow.db').as_posix()}")
        mlflow.set_registry_uri(f"sqlite:///{(root / 'mlflow.db').as_posix()}")
        experiment = mlflow.create_experiment("champion-test", artifact_location=(root / "art").as_uri())
        mlflow.set_experiment(experiment_id=experiment)
        self.client = MlflowClient()

    def tearDown(self):
        mlflow.set_tracking_uri(self.old_uri)
        self.folder.cleanup()

    def register(self, name, model):
        with mlflow.start_run() as run:
            mlflow.pyfunc.log_model(name="model", python_model=model, registered_model_name=name,
                                    input_example=PROBE_ORDERS)
        version = self.client.search_model_versions(f"name='{name}'", order_by=["version_number DESC"])[0]
        return str(version.version), run.info.run_id

    def go(self, name, version, run_id, **kwargs):
        return promote(self.client, mlflow.pyfunc.load_model, name=name, version=version,
                       expected_run_id=run_id, decision="PBI-21 record (test)", **kwargs)

    def test_promote_sets_alias_loads_and_records_pointer(self):
        version, run_id = self.register("cand-a", ThresholdModel(40))
        evidence = self.go("cand-a", version, run_id, expected_flags=[0, 0, 1, 1, 0, 1])
        self.assertEqual(str(self.client.get_model_version_by_alias("cand-a", "champion").version), version)
        self.assertEqual(evidence["run_id"], run_id)
        self.assertEqual(evidence["probe_flags"], [0, 0, 1, 1, 0, 1])
        self.assertIsNone(evidence["previous_champion"])
        self.assertTrue(all(c["ok"] for c in evidence["checks"]))
        block = pointer_markdown(evidence)
        self.assertIn("`models:/cand-a@champion`", block)
        self.assertIn(run_id, block)

    def test_wrong_run_is_refused_before_any_change(self):
        version, _ = self.register("cand-a", ThresholdModel(40))
        with self.assertRaisesRegex(PromotionError, "approved run"):
            self.go("cand-a", version, "not-the-approved-run")
        with self.assertRaises(Exception):
            self.client.get_model_version_by_alias("cand-a", "champion")

    def test_dry_run_changes_nothing(self):
        version, run_id = self.register("cand-a", ThresholdModel(40))
        evidence = self.go("cand-a", version, run_id, dry_run=True)
        self.assertTrue(evidence["dry_run"])
        with self.assertRaises(Exception):
            self.client.get_model_version_by_alias("cand-a", "champion")

    def test_dry_run_loads_version_with_custom_probe(self):
        version, run_id = self.register("cand-a", ThresholdModel(40))
        evidence = self.go("cand-a", version, run_id, dry_run=True,
                           probe=PROBE_ORDERS.iloc[[2]], expected_flags=[1])
        self.assertEqual(evidence["probe_flags"], [1])
        self.assertNotIn("champion", self.client.get_registered_model("cand-a").aliases)

    def test_alias_load_failure_restores_previous_version(self):
        previous, previous_run = self.register("cand-a", ThresholdModel(40))
        self.go("cand-a", previous, previous_run)
        version, run_id = self.register("cand-a", ThresholdModel(10))

        def load(uri):
            if uri.endswith("@champion"):
                raise RuntimeError("alias load failed")
            return mlflow.pyfunc.load_model(uri)

        with self.assertRaisesRegex(PromotionError, "original aliases verified"):
            promote(self.client, load, name="cand-a", version=version,
                    expected_run_id=run_id, decision="test")
        self.assertEqual(str(self.client.get_registered_model("cand-a").aliases["champion"]), previous)

    def test_moving_to_another_name_retires_old_alias_and_keeps_rollback(self):
        va, ra = self.register("cand-a", ThresholdModel(40))
        self.go("cand-a", va, ra)
        vb, rb = self.register("cand-b", ThresholdModel(10))
        evidence = self.go("cand-b", vb, rb, retire_names=["cand-a"])
        self.assertEqual(evidence["retired"], [{"name": "cand-a", "version": va, "run_id": ra}])
        with self.assertRaises(Exception):
            self.client.get_model_version_by_alias("cand-a", "champion")
        self.assertEqual(self.client.get_model_version_by_alias("cand-b", "champion").run_id, rb)

    def test_new_version_on_same_name_records_previous_for_rollback(self):
        v1, r1 = self.register("cand-a", ThresholdModel(40))
        self.go("cand-a", v1, r1)
        v2, r2 = self.register("cand-a", ThresholdModel(10))
        evidence = self.go("cand-a", v2, r2)
        self.assertEqual(evidence["previous_champion"]["version"], v1)
        self.assertIn(f"--version {v1}", evidence["rollback"])

    def test_model_returning_scores_fails(self):
        version, run_id = self.register("cand-a", ScoreOnlyModel())
        with self.assertRaisesRegex(PromotionError, "0/1 flags"):
            self.go("cand-a", version, run_id)

    def test_flags_different_from_owner_evidence_fail(self):
        version, run_id = self.register("cand-a", ThresholdModel(40))
        with self.assertRaisesRegex(PromotionError, "owner's evidence"):
            self.go("cand-a", version, run_id, expected_flags=[1, 1, 1, 1, 1, 1])

    def test_retire_same_name_and_missing_decision_are_refused(self):
        version, run_id = self.register("cand-a", ThresholdModel(40))
        with self.assertRaisesRegex(PromotionError, "DIFFERENT"):
            self.go("cand-a", version, run_id, retire_names=["cand-a"])
        with self.assertRaisesRegex(PromotionError, "decision"):
            promote(self.client, mlflow.pyfunc.load_model, name="cand-a", version=version,
                    expected_run_id=run_id, decision=" ")


class FlagsFromTests(unittest.TestCase):
    def test_accepts_flag_column_array_and_rejects_scores(self):
        self.assertEqual(flags_from(pd.DataFrame({"fraud_score": [.2, .9], "flag_for_review": [0, 1]})), [0, 1])
        self.assertEqual(flags_from(np.array([1, 0, 1])), [1, 0, 1])
        with self.assertRaises(PromotionError):
            flags_from(np.array([0.2, 0.9]))
        with self.assertRaises(PromotionError):
            flags_from(pd.DataFrame({"a": [0, 1], "b": [1, 0]}))


if __name__ == "__main__":
    unittest.main()

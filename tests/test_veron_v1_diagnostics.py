"""PBI-24 (Veron): V1 diagnostics on synthetic practice_perf data (PBI-47).

Approval links in the config are test placeholders. No RDS, MLflow server or network needed.
"""
import contextlib
import hashlib
import io
import json
import shutil
import tempfile
import unittest
from pathlib import Path

import pandas as pd

from src.data.clean import clean_batch, load_batch
from src.data.join import join_labelled_orders
from src.ml.models import veron_v1_diagnostics as diagnostics
from src.ml.models.veron_v1 import base_dataset_version, main as train_main
from src.ml.splits import candidate_references

BATCHES = Path(__file__).resolve().parent / "fixtures" / "batches"


class DiagnosticsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = Path(tempfile.mkdtemp())
        cls.data, cls.refs = cls.root / "raw", cls.root / "refs"
        cls.data.mkdir()
        cls.refs.mkdir()
        for name in ("customers", "orders", "labels"):
            shutil.copy(BATCHES / f"{name}_practice_perf.csv", cls.data / f"{name}_base.csv")
        cleaned = clean_batch(load_batch(BATCHES, "practice_perf"))
        labelled = join_labelled_orders(cleaned.customers, cleaned.orders, cleaned.labels).data
        refs = candidate_references(labelled)
        files = {}
        for split in ("base_train_v1", "base_selection_val_v1"):          # no final-test file
            path = cls.refs / f"candidate_{split}.csv"
            refs.loc[refs["split"].eq(split)].to_csv(path, index=False, lineterminator="\n")
            files[path.name] = hashlib.sha256(path.read_bytes()).hexdigest()
        cls.config = cls.root / "model_evaluation.json"
        cls.config.write_text(json.dumps({
            "status": "approved", "protocol_version": "test", "selection_reference": "base_selection_val_v1",
            "minimum_recall": 0.6, "group_by_customer": True, "cv_folds": 5, "seed": 42,
            "approval_links": {n: "https://github.com/example/test-only" for n in ("shajesh", "veron", "elan", "titus")},
            "dataset_version": base_dataset_version(cls.data), "reference_files": files}))
        cls.run_dir = cls.root / "run1"
        with contextlib.redirect_stdout(io.StringIO()):
            assert train_main(["--data-dir", str(cls.data), "--reference-dir", str(cls.refs),
                               "--artifact-dir", str(cls.run_dir), "--config", str(cls.config)]) == 0
        cls.out, cls.overall, cls.tables, cls.bands, cls.folds, cls.by_country = diagnostics.diagnose(
            cls.data, cls.refs, cls.run_dir, cls.config)
        cls.result = json.loads((cls.run_dir / "result.json").read_text())

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.root)

    def test_writes_every_output_without_the_final_test_file(self):
        expected = {"overall.json", "folds.csv", "value_bands.csv", "segments_country_x_value.csv", "false_positives.csv", "false_negatives.csv",
                    "observed_vs_expected_payment_country.png", "recall_by_order_value.png", "recall_by_country_and_value.png", "fold_recall.png",
                    *(f"segments_{name}.csv" for name in diagnostics.SEGMENTS)}
        self.assertTrue(expected <= {path.name for path in self.out.iterdir()})
        self.assertFalse(self.overall["final_test_read"])
        self.assertEqual(self.overall["selection"], self.result["metrics"])     # same model, same data

    def test_segment_tables_add_up_to_the_confusion_matrix(self):
        metrics = self.result["metrics"]
        for name, table in self.tables.items():
            with self.subTest(segment=name):
                self.assertEqual(int(table["orders"].sum()), metrics["support_total"])
                self.assertEqual(int(table["missed_fraud"].sum()), metrics["false_negatives"])
                self.assertEqual(int(table["false_positives"].sum()), metrics["false_positives"])
                self.assertAlmostEqual(table["share_of_missed_fraud"].sum(), 1.0)
        self.assertEqual(int(self.bands["orders"].sum()), metrics["support_total"])
        self.assertEqual(int(self.by_country["orders"].sum()), metrics["support_total"])
        self.assertEqual(list(self.bands["value_band"]), [f"D{i}" for i in range(1, len(self.bands) + 1)])
        # Undoing the class weights, the model's expected fraud is close to the real total.
        self.assertAlmostEqual(self.overall["overall_observed_vs_expected"], 1.0, delta=0.15)
        self.assertEqual(len(self.folds), 5)

    def test_examples_contain_inputs_and_scores_but_no_ids(self):
        for name in ("false_positives.csv", "false_negatives.csv"):
            frame = pd.read_csv(self.out / name)
            self.assertNotIn("order_id", frame.columns)
            self.assertNotIn("customer_id", frame.columns)
            self.assertIn("score", frame.columns)

    def test_changed_model_file_is_refused(self):
        copy = self.root / "tampered"
        shutil.copytree(self.run_dir, copy)
        result = json.loads((copy / "result.json").read_text())
        result["artifact"]["path"] = str(copy / Path(result["artifact"]["path"]).name)
        (copy / "result.json").write_text(json.dumps(result))
        with open(result["artifact"]["path"], "ab") as handle:
            handle.write(b"x")
        with self.assertRaises(SystemExit):
            diagnostics.diagnose(self.data, self.refs, copy, self.config)


if __name__ == "__main__":
    unittest.main()

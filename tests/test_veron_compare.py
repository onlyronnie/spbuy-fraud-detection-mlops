"""PBI-25 T02 (Veron): V1 vs V2 comparison on the same selection rows. Practice data only; no RDS/MLflow."""
import hashlib
import json
import shutil
import tempfile
import unittest
from pathlib import Path

import pandas as pd

from src.ml.models import veron_compare, veron_v1, veron_v2
from tests.test_veron_v1 import BATCHES, CONFIG, REFS


class CompareTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp())
        self.data, self.refs = self.folder / "raw", self.folder / "refs"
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
        self.config.write_text(json.dumps({**CONFIG, "dataset_version": veron_v1.base_dataset_version(self.data),
                                           "reference_files": files}))
        args = ["--data-dir", str(self.data), "--reference-dir", str(self.refs), "--config", str(self.config)]
        self.assertEqual(veron_v1.main([*args, "--artifact-dir", str(self.folder / "v1")]), 0)
        self.assertEqual(veron_v2.main(["train", *args, "--artifact-dir", str(self.folder / "v2"),
                                        "--c-evidence", str(self.folder / "none.json")]), 0)
        self.args = args

    def tearDown(self):
        shutil.rmtree(self.folder)

    def test_comparison_matches_both_results_and_countries_add_up(self):
        output = self.folder / "comparison"
        code = veron_compare.main([*self.args, "--v1", str(self.folder / "v1"), "--v2", str(self.folder / "v2"),
                                   "--output", str(output)])
        self.assertEqual(code, 0)
        overall = pd.read_csv(output / "overall.csv", index_col=0)
        countries = pd.read_csv(output / "by_country.csv", index_col=0)
        for name in ("v1", "v2"):
            saved = json.loads((self.folder / name / "result.json").read_text())["metrics"]
            self.assertEqual(int(overall.loc["true_positives", name]), saved["true_positives"])
            self.assertEqual(int(countries[f"{name}_missed"].sum()), saved["false_negatives"])
            self.assertEqual(int(countries[f"{name}_false_alarms"].sum()), saved["false_positives"])
        self.assertEqual(int(countries["orders"].sum()), int(overall.loc["support_total", "v1"]))

    def test_a_changed_model_file_is_refused(self):
        result = json.loads((self.folder / "v2" / "result.json").read_text())
        with open(result["artifact"]["path"], "ab") as handle:
            handle.write(b"tampered")
        with self.assertRaises(SystemExit):
            veron_compare.load_checked(self.folder / "v2")


if __name__ == "__main__":
    unittest.main()

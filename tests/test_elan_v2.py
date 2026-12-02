"""PBI-25 (Elan) tests: V2 changes exactly one V1 setting and keeps the V1 contract behaviour."""

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.ml.models import elan_v1, elan_v2  # noqa: E402
from src.ml.training_contract import validate_result  # noqa: E402
from tests.test_elan_v1 import request  # noqa: E402


class V2DesignTests(unittest.TestCase):
    def test_exactly_one_setting_differs_from_v1(self):
        changed = {k for k in elan_v2.SETTINGS if elan_v2.SETTINGS[k] != elan_v1.SETTINGS.get(k)}
        self.assertEqual(changed, {"min_samples_leaf"})
        self.assertEqual(set(elan_v2.SETTINGS), set(elan_v1.SETTINGS))
        self.assertEqual(elan_v2.SETTINGS["min_samples_leaf"], 200)

    def test_v1_settings_are_not_modified_by_importing_v2(self):
        self.assertEqual(elan_v1.SETTINGS["min_samples_leaf"], 20)

    def test_v2_trains_through_the_contract_with_its_own_identity(self):
        with tempfile.TemporaryDirectory() as folder:
            result = elan_v2.train(request(folder, model_version="elan-hgb-v2"))
            validate_result(result)
            self.assertEqual(result["status"], "success")
            self.assertTrue(result["artifact"]["path"].endswith("elan_v2.joblib"))
            self.assertTrue((Path(folder) / "elan_v2_metadata.json").is_file())
            self.assertFalse((Path(folder) / "elan_v1.joblib").exists())


if __name__ == "__main__":
    unittest.main()

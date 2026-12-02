"""PBI-36: settings come from .env / environment, never from source code."""

import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest import mock

from src.config import ROOT, ConfigError, load_settings

SECRET = "s3cr3t!@#pass"
GOOD = {"RDS_HOST": "db.example.com", "RDS_PORT": "3306", "RDS_USER": "tester",
        "RDS_PASSWORD": SECRET, "RDS_DB": "spbuy",
        "MLFLOW_TRACKING_URI": "http://mlflow.example.com"}


# Created before any test clears the environment, so Python's temp folder
# (TEMP/TMP) is still known and files never land in the project folder.
TEMP_DIR = tempfile.TemporaryDirectory()
_count = 0


def env_file(values):
    global _count
    _count += 1
    path = Path(TEMP_DIR.name) / f"test_{_count}.env"
    path.write_text("".join(f"{k}={v}\n" for k, v in values.items()))
    return path


def tearDownModule():
    TEMP_DIR.cleanup()


class ConfigTests(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.dict(os.environ, {}, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_reads_every_setting_from_env_file(self):
        settings = load_settings(env_file(GOOD))
        self.assertEqual(settings.rds_host, "db.example.com")
        self.assertEqual(settings.rds_port, 3306)
        self.assertEqual(settings.rds_db, "spbuy")
        self.assertEqual(settings.require_mlflow(), "http://mlflow.example.com")

    def test_changed_endpoint_needs_no_code_edit(self):
        first = load_settings(env_file(GOOD))
        os.environ.clear()
        second = load_settings(env_file({**GOOD, "RDS_HOST": "new-db.example.com", "RDS_PORT": "3307"}))
        self.assertNotEqual(first.rds_host, second.rds_host)
        self.assertEqual(second.rds_port, 3307)

    def test_real_environment_variable_wins_over_env_file(self):
        os.environ["RDS_HOST"] = "from-environment"
        self.assertEqual(load_settings(env_file(GOOD)).rds_host, "from-environment")

    def test_missing_settings_are_named(self):
        values = {k: v for k, v in GOOD.items() if k not in ("RDS_HOST", "RDS_PASSWORD")}
        with self.assertRaisesRegex(ConfigError, "RDS_HOST, RDS_PASSWORD"):
            load_settings(env_file(values))

    def test_blank_setting_counts_as_missing(self):
        with self.assertRaisesRegex(ConfigError, "RDS_USER"):
            load_settings(env_file({**GOOD, "RDS_USER": "  "}))

    def test_invalid_port_is_rejected(self):
        for port in ["abc", "0", "70000"]:
            with self.subTest(port=port):
                os.environ.clear()
                with self.assertRaisesRegex(ConfigError, "RDS_PORT"):
                    load_settings(env_file({**GOOD, "RDS_PORT": port}))

    def test_missing_mlflow_only_fails_when_needed(self):
        settings = load_settings(env_file({k: v for k, v in GOOD.items() if k != "MLFLOW_TRACKING_URI"}))
        with self.assertRaisesRegex(ConfigError, "MLFLOW_TRACKING_URI"):
            settings.require_mlflow()

    def test_blank_mlflow_uri_counts_as_missing(self):
        # .env.example leaves MLFLOW_TRACKING_URI blank until PBI-13 gives the real URL.
        settings = load_settings(env_file({**GOOD, "MLFLOW_TRACKING_URI": ""}))
        with self.assertRaisesRegex(ConfigError, "MLFLOW_TRACKING_URI"):
            settings.require_mlflow()

    def test_password_never_shown(self):
        settings = load_settings(env_file(GOOD))
        self.assertNotIn(SECRET, repr(settings))
        self.assertNotIn(SECRET, str(settings))
        self.assertNotIn(SECRET, str(settings.rds_url()))        # SQLAlchemy masks it
        values = {k: v for k, v in GOOD.items() if k != "RDS_HOST"}
        os.environ.clear()
        try:
            load_settings(env_file(values))
        except ConfigError as error:
            self.assertNotIn(SECRET, str(error))

    def test_url_escapes_special_characters(self):
        url = load_settings(env_file(GOOD)).rds_url()
        self.assertEqual(url.password, SECRET)
        self.assertEqual(url.drivername, "mysql+pymysql")
        self.assertEqual((url.host, url.port, url.database), ("db.example.com", 3306, "spbuy"))


class SecretSafetyTests(unittest.TestCase):
    def test_env_file_is_ignored_by_git(self):
        result = subprocess.run(["git", "check-ignore", "-q", ".env"], cwd=ROOT)
        self.assertEqual(result.returncode, 0, ".env must be listed in .gitignore")

    def test_example_file_has_only_placeholders(self):
        text = (ROOT / ".env.example").read_text()
        self.assertIn("RDS_PASSWORD=change-me", text)
        self.assertNotIn("rds.amazonaws.com\n", text.replace("your-rds-endpoint.rds.amazonaws.com", ""))

    def test_no_password_in_tracked_source(self):
        files = subprocess.run(["git", "ls-files", "*.py", "*.md", "*.sql", "*.yaml", "*.yml"],
                               cwd=ROOT, capture_output=True, text=True).stdout.split()
        for name in files:
            text = (ROOT / name).read_text(encoding="utf-8", errors="ignore")
            self.assertNotRegex(text, r"(?m)^\s*RDS_PASSWORD\s*=\s*(?!change-me\s*$)\S+", name)


if __name__ == "__main__":
    unittest.main()

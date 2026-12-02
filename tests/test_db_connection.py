"""PBI-10: tests for the shared RDS connection helper (src/db/connection.py).

Offline tests always run. Live tests use your .env and the team RDS; they are
skipped if .env is missing. Nothing is written to any shared table.
"""

from dataclasses import replace
import unittest

import pymysql
from sqlalchemy.exc import OperationalError

from src.config import ConfigError, Settings, load_settings
from src.db.connection import (DatabaseError, check_read, check_rollback,
                               explained_errors, get_engine)

SECRET = "s3cr3t!@#pass"
FAKE = Settings(rds_host="db.example.com", rds_port=3306, rds_user="tester",
                rds_password=SECRET, rds_db="spbuy")


def driver_error(code, message):
    """A SQLAlchemy error wrapping a PyMySQL error, the same shape as a real failure."""
    return OperationalError("SELECT 1", None, pymysql.err.OperationalError(code, message))


class OfflineTests(unittest.TestCase):
    def test_engine_uses_settings_without_connecting(self):
        engine = get_engine(FAKE)
        url = engine.url
        self.assertEqual((url.drivername, url.host, url.port, url.database, url.username),
                         ("mysql+pymysql", "db.example.com", 3306, "spbuy", "tester"))
        self.assertNotIn(SECRET, str(url))
        self.assertNotIn(SECRET, repr(engine))
        engine.dispose()

    def test_error_codes_get_clear_messages_without_password(self):
        cases = {1045: "RDS_PASSWORD", 2003: "cannot reach", 1049: "RDS_DB", 2005: "RDS_HOST"}
        for code, expected in cases.items():
            with self.subTest(code=code):
                with self.assertRaises(DatabaseError) as caught:
                    with explained_errors():
                        # Raw driver text includes the secret: it must never be passed on.
                        raise driver_error(code, f"failed for 'tester' using {SECRET}")
                message = str(caught.exception)
                self.assertIn(expected, message)
                self.assertIn(str(code), message)
                self.assertNotIn(SECRET, message)

    def test_unknown_error_code_is_still_explained(self):
        with self.assertRaisesRegex(DatabaseError, "database error"):
            with explained_errors():
                raise driver_error(9999, "something unexpected")

    def test_unreachable_server_gives_clear_error(self):
        engine = get_engine(replace(FAKE, rds_host="127.0.0.1", rds_port=9), timeout=3)
        try:
            with self.assertRaisesRegex(DatabaseError, "cannot reach"):
                check_read(engine)
        finally:
            engine.dispose()


class LiveRdsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            cls.settings = load_settings()
        except ConfigError:
            raise unittest.SkipTest("no .env: live RDS tests skipped")
        cls.engine = get_engine(cls.settings)

    @classmethod
    def tearDownClass(cls):
        cls.engine.dispose()

    def test_read_returns_server_and_schema(self):
        info = check_read(self.engine)
        self.assertTrue(info["version"].startswith("8."))
        self.assertEqual(info["schema"], self.settings.rds_db)

    def test_transaction_rolls_back(self):
        self.assertTrue(check_rollback(self.engine))

    def test_wrong_password_is_explained_without_showing_it(self):
        wrong = self.settings.rds_password + "-wrong"
        engine = get_engine(replace(self.settings, rds_password=wrong))
        try:
            with self.assertRaises(DatabaseError) as caught:
                check_read(engine)
        finally:
            engine.dispose()
        message = str(caught.exception)
        self.assertIn("1045", message)
        self.assertIn("RDS_PASSWORD", message)
        self.assertNotIn(wrong, message)
        self.assertNotIn(self.settings.rds_password, message)


if __name__ == "__main__":
    unittest.main()
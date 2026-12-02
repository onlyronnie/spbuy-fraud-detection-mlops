"""Titus analytics: every database error goes through the shared sanitized-error helper.

A driver error is injected (the way a failed RDS call looks: a SQLAlchemy error wrapping a PyMySQL error whose
text contains a host name and a password). Each read path must raise the shared DatabaseError, with the MySQL
code and the plain reason, and without the injected host or password. No RDS needed.
"""
import unittest
from unittest import mock

import pymysql.err
from sqlalchemy.exc import OperationalError

from src.analytics.titus import combined_read, query_1, query_2, query_3
from src.db.connection import DatabaseError

SECRET_HOST = "secret-host.example.com"
SECRET_PASSWORD = "hunter2-not-a-real-password"
SENSITIVE = (SECRET_HOST, SECRET_PASSWORD)


def injected_error(code=2003):
    text = f"Can't connect to MySQL server on '{SECRET_HOST}' (timed out) user=x password={SECRET_PASSWORD}"
    return OperationalError("SELECT 1", {}, pymysql.err.OperationalError(code, text))


def engine_failing_on_connect(code=2003):
    engine = mock.MagicMock()
    engine.connect.side_effect = injected_error(code)
    return engine


def engine_failing_on_read(code=2003):
    """connect() works; the query itself fails (pd.read_sql is patched by the caller)."""
    engine = mock.MagicMock()
    engine.connect.return_value.__enter__.return_value = mock.MagicMock()
    return engine


class SanitizedErrorTests(unittest.TestCase):
    def assert_sanitized(self, error, code):
        message = str(error.exception)
        self.assertIn(f"[MySQL {code}]", message)
        for secret in SENSITIVE:
            self.assertNotIn(secret, message)
            self.assertNotIn(secret, repr(error.exception))
        self.assertIsNone(error.exception.__cause__)            # the raw driver error is not chained on

    def test_every_query_module_sanitizes_a_connect_error(self):
        for module in (query_1, query_2, query_3):
            with self.subTest(module=module.__name__):
                with self.assertRaises(DatabaseError) as error:
                    module.load_summary(engine_failing_on_connect())
                self.assert_sanitized(error, 2003)

    def test_every_query_module_sanitizes_an_error_during_the_read(self):
        for module in (query_1, query_2, query_3):
            with self.subTest(module=module.__name__):
                with mock.patch.object(module.pd, "read_sql", side_effect=injected_error(2013)):
                    with self.assertRaises(DatabaseError) as error:
                        module.load_summary(engine_failing_on_read())
                self.assert_sanitized(error, 2013)

    def test_login_error_gets_its_own_reason(self):
        with self.assertRaises(DatabaseError) as error:
            query_3.load_summary(engine_failing_on_connect(1045))
        self.assert_sanitized(error, 1045)
        self.assertIn("RDS_USER", str(error.exception))

    def test_combined_read_sanitizes_connect_and_read_errors(self):
        with self.assertRaises(DatabaseError) as error:
            combined_read.load_groups(engine_failing_on_connect())
        self.assert_sanitized(error, 2003)
        with mock.patch.object(combined_read.pd, "read_sql", side_effect=injected_error(2013)):
            with self.assertRaises(DatabaseError) as error:
                combined_read.load_groups(engine_failing_on_read())
        self.assert_sanitized(error, 2013)

    def test_prefect_task_sanitizes_the_error_it_logs(self):
        from src.analytics.titus import prefect_flow
        with mock.patch.object(prefect_flow, "get_engine", return_value=engine_failing_on_connect()):
            with self.assertRaises(DatabaseError) as error:
                prefect_flow.query_rds.fn()
        self.assert_sanitized(error, 2003)

    def test_prefect_task_disposes_the_engine_even_when_the_read_fails(self):
        from src.analytics.titus import prefect_flow
        engine = engine_failing_on_connect()
        with mock.patch.object(prefect_flow, "get_engine", return_value=engine):
            with self.assertRaises(DatabaseError):
                prefect_flow.query_rds.fn()
        engine.dispose.assert_called_once()


if __name__ == "__main__":
    unittest.main()

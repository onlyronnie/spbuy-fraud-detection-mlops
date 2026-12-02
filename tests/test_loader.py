"""PBI-31: loading NEW batches into RDS, in a separate throwaway schema.

Creates `spbuy_loader31_test` from sql/schema.sql, loads PBI-47 practice batches through
load_new_batch() (validate -> clean -> load), and drops the schema at the end. The real
`spbuy` schema is never touched. Skipped when .env is missing or the RDS cannot be reached.
"""
import json
import unittest
from pathlib import Path
from unittest import mock

from sqlalchemy import create_engine, text

import src.db.load as loader
from src.config import ConfigError, load_settings
from src.data.clean import FatalBatchError, clean_batch, load_batch
from src.db.load import (batch_state, load_cleaned_batch, load_new_batch, rds_counts,
                         record_post_load)
from tests.test_load import schema_statements

TEST_SCHEMA = "spbuy_loader31_test"
BATCHES = Path(__file__).resolve().parent / "fixtures" / "batches"
MANIFEST = json.loads((BATCHES / "manifest.json").read_text())["batches"]
SNAPSHOT_SQL = ("SELECT * FROM customer_snapshots WHERE batch_id = :b "
                "ORDER BY country_code, customer_id")


def fail_on_call(number):
    """Stand-in for loader._insert_new that raises on the given call (1 = snapshots,
    2 = orders, 3 = labels), so a load fails in the middle of its transaction."""
    real, calls = loader._insert_new, {"n": 0}

    def flaky(connection, table, columns):
        calls["n"] += 1
        if calls["n"] == number:
            raise RuntimeError(f"forced failure while inserting {table}")
        return real(connection, table, columns)
    return flaky


class NewBatchLoaderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            settings = load_settings()
        except ConfigError as error:
            raise unittest.SkipTest(f"no RDS settings: {error}")
        assert TEST_SCHEMA != settings.rds_db, "test schema must differ from the real one"
        admin = create_engine(settings.rds_url().set(database=None),
                              connect_args={"connect_timeout": 10})
        try:
            with admin.begin() as connection:
                connection.execute(text(f"DROP DATABASE IF EXISTS {TEST_SCHEMA}"))
                connection.execute(text(f"CREATE DATABASE {TEST_SCHEMA}"))
        except Exception as error:
            admin.dispose()
            raise unittest.SkipTest(f"RDS not reachable: {type(error).__name__}")
        cls.admin = admin
        cls.engine = create_engine(settings.rds_url().set(database=TEST_SCHEMA))
        with cls.engine.begin() as connection:
            for statement in schema_statements():
                connection.execute(text(statement))
        cls.first_report, cls.first_counts = load_new_batch(cls.engine, BATCHES, "practice_valid")

    @classmethod
    def tearDownClass(cls):
        cls.engine.dispose()
        with cls.admin.begin() as connection:
            connection.execute(text(f"DROP DATABASE IF EXISTS {TEST_SCHEMA}"))
        cls.admin.dispose()

    def rows(self, sql, **params):
        with self.engine.connect() as connection:
            return [tuple(r) for r in connection.execute(text(sql), params)]

    def scalar(self, sql, **params):
        with self.engine.connect() as connection:
            return connection.execute(text(sql), params).scalar()

    def test_1_new_batch_logs_inserted_updated_skipped_rejected(self):
        rows = MANIFEST["practice_valid"]["rows"]
        counts = {c["table"]: c for c in self.first_counts}
        self.assertEqual(counts["customer_snapshots"]["inserted"], rows["customers"])
        self.assertEqual(counts["orders"]["inserted"], rows["orders"])
        self.assertEqual(counts["labels"]["inserted"], rows["labels"])
        for row in self.first_counts:
            self.assertEqual((row["updated"], row["skipped"], row["rejected"]), (0, 0, 0), row)
            self.assertEqual(row["batch_id"], "practice_valid")
        status, message = batch_state(self.engine, "practice_valid")
        self.assertEqual(status, "loaded")
        self.assertIn("post_load retrain_and_log: pending", message)

    def test_2_rerun_inserts_nothing_and_changes_nothing(self):
        before = self.rows(SNAPSHOT_SQL, b="practice_valid")
        counts_before = rds_counts(self.engine, "practice_valid")
        _, counts = load_new_batch(self.engine, BATCHES, "practice_valid")
        for row in counts:
            self.assertEqual(row["inserted"], 0, row)
            self.assertEqual(row["rejected"], 0, row)
        self.assertEqual(rds_counts(self.engine, "practice_valid"), counts_before)
        self.assertEqual(self.rows(SNAPSHOT_SQL, b="practice_valid"), before)
        self.assertEqual(self.scalar("SELECT COUNT(*) - COUNT(DISTINCT country_code, order_id) "
                                     "FROM orders"), 0)

    def test_3_repeat_batch_adds_snapshots_and_keeps_old_histories(self):
        planted = MANIFEST["practice_repeat"]["planted"]
        before = self.rows(SNAPSHOT_SQL, b="practice_valid")
        _, counts = load_new_batch(self.engine, BATCHES, "practice_repeat")
        counts = {c["table"]: c for c in counts}
        self.assertEqual(counts["orders"]["inserted"], planted["new_orders"])
        self.assertEqual(counts["orders"]["skipped"], planted["orders_already_in_practice_valid"])
        # Old and new snapshots side by side: re-sent customers now have one per batch.
        both = self.scalar(
            "SELECT COUNT(*) FROM (SELECT country_code, customer_id FROM customer_snapshots "
            "WHERE batch_id IN ('practice_valid', 'practice_repeat') "
            "GROUP BY country_code, customer_id HAVING COUNT(*) = 2) t")
        self.assertEqual(both, planted["customers_already_in_practice_valid"])
        self.assertEqual(self.rows(SNAPSHOT_SQL, b="practice_valid"), before)
        self.assertEqual(self.scalar("SELECT COUNT(*) FROM labels WHERE batch_id = 'practice_valid' "
                                     "AND snapshot_batch_id <> 'practice_valid'"), 0)

    def test_4_failure_mid_load_rolls_back_everything(self):
        batch = clean_batch(load_batch(BATCHES, "practice_unmatched"))
        with mock.patch.object(loader, "_insert_new", side_effect=fail_on_call(2)):
            with self.assertRaises(RuntimeError):
                load_cleaned_batch(self.engine, batch, "broken")
        counts = rds_counts(self.engine, "broken")
        self.assertEqual(counts["status"], "failed")
        self.assertEqual(counts["customer_snapshots"] + counts["orders"] + counts["labels"]
                         + counts["customers_first_seen"], 0)

    def test_5_failed_rerun_of_a_loaded_batch_stays_loaded(self):
        counts_before = rds_counts(self.engine, "practice_valid")
        batch = clean_batch(load_batch(BATCHES, "practice_valid"))
        with mock.patch.object(loader, "_insert_new", side_effect=fail_on_call(1)):
            with self.assertRaises(RuntimeError):
                load_cleaned_batch(self.engine, batch, "practice_valid")
        status, message = batch_state(self.engine, "practice_valid")
        self.assertEqual(status, "loaded")
        self.assertTrue(message.startswith("rerun failed, earlier load kept"), message)
        self.assertEqual(rds_counts(self.engine, "practice_valid"), counts_before)

    def test_6_post_commit_failure_is_recorded_and_rerun_is_safe(self):
        record_post_load(self.engine, "practice_repeat", "retrain", "failed", "MLflow unreachable")
        status, message = batch_state(self.engine, "practice_repeat")
        self.assertEqual(status, "loaded")
        self.assertIn("post_load retrain: failed (MLflow unreachable)", message)
        counts_before = rds_counts(self.engine, "practice_repeat")
        _, counts = load_new_batch(self.engine, BATCHES, "practice_repeat")
        self.assertTrue(all(row["inserted"] == 0 for row in counts), counts)
        self.assertEqual(rds_counts(self.engine, "practice_repeat"), counts_before)
        self.assertIn("post_load retrain_and_log: pending", batch_state(self.engine, "practice_repeat")[1])

    def test_7_fatal_batch_never_reaches_rds(self):
        with self.assertRaises(FatalBatchError):
            load_new_batch(self.engine, BATCHES, "practice_missing_column")
        self.assertEqual(batch_state(self.engine, "practice_missing_column"), (None, None))


if __name__ == "__main__":
    unittest.main()

"""PBI-11: loader tests on the real RDS, in a separate throwaway schema.

The tests create `spbuy_loader_test` from sql/schema.sql, load the PBI-47
practice batches, and drop that schema at the end. The real `spbuy` schema is
never touched. Skipped when .env is missing or the RDS cannot be reached.
"""

from dataclasses import replace
import json
from pathlib import Path
import time
import unittest

from sqlalchemy import create_engine, text

from src.config import ROOT, ConfigError, load_settings
from src.data.clean import clean_batch, load_batch
from src.db.load import load_cleaned_batch, rds_counts

TEST_SCHEMA = "spbuy_loader_test"
BATCHES = Path(__file__).resolve().parent / "fixtures" / "batches"
MANIFEST = json.loads((BATCHES / "manifest.json").read_text())["batches"]


def schema_statements():
    sql = (ROOT / "sql" / "schema.sql").read_text()
    sql = "\n".join(line for line in sql.splitlines() if not line.strip().startswith("--"))
    sql = sql.replace("CREATE DATABASE IF NOT EXISTS spbuy;", "").replace("USE spbuy;", "")
    return [part.strip() for part in sql.split(";") if part.strip()]


def cleaned(suffix):
    return clean_batch(load_batch(BATCHES, suffix))


class LoaderTests(unittest.TestCase):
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
        cls.first = load_cleaned_batch(cls.engine, cleaned("practice_valid"), "valid")

    @classmethod
    def tearDownClass(cls):
        cls.engine.dispose()
        with cls.admin.begin() as connection:
            connection.execute(text(f"DROP DATABASE IF EXISTS {TEST_SCHEMA}"))
        cls.admin.dispose()

    def scalar(self, sql, **params):
        with self.engine.connect() as connection:
            return connection.execute(text(sql), params).scalar()

    def test_1_first_load_stores_every_row(self):
        rows = MANIFEST["practice_valid"]["rows"]
        counts = rds_counts(self.engine, "valid")
        self.assertEqual(counts["status"], "loaded")
        self.assertEqual(counts["customer_snapshots"], rows["customers"])
        self.assertEqual(counts["orders"], rows["orders"])
        self.assertEqual(counts["labels"], rows["labels"])
        self.assertEqual(counts["labelled_orders"], rows["orders"])
        self.assertEqual(self.first["orders"]["new"], rows["orders"])

    def test_2_rerun_same_batch_inserts_nothing(self):
        before = rds_counts(self.engine, "valid")
        report = load_cleaned_batch(self.engine, cleaned("practice_valid"), "valid")
        for table in ("orders", "labels", "customer_snapshots"):
            self.assertEqual(report[table]["new"], 0, table)
            self.assertEqual(report[table]["rejected"], 0, table)
            self.assertEqual(report[table]["skipped"], report[table]["staged"], table)
        self.assertEqual(rds_counts(self.engine, "valid"), before)

    def test_3_repeat_batch_adds_only_new_orders_and_keeps_old_snapshots(self):
        planted = MANIFEST["practice_repeat"]["planted"]
        report = load_cleaned_batch(self.engine, cleaned("practice_repeat"), "repeat")
        self.assertEqual(report["orders"]["new"], planted["new_orders"])
        self.assertEqual(report["orders"]["skipped"], planted["orders_already_in_practice_valid"])
        self.assertEqual(report["customers"]["new"], planted["new_customers"])
        # Orders loaded in 'valid' still point to the 'valid' customer snapshot.
        self.assertEqual(self.scalar(
            "SELECT COUNT(*) FROM labels WHERE batch_id = 'valid' AND snapshot_batch_id <> 'valid'"), 0)

    def test_4_changed_value_for_existing_key_is_rejected_not_overwritten(self):
        batch = cleaned("practice_valid")
        key = batch.orders.iloc[0][["country_code", "order_id"]].tolist()
        original = self.scalar("SELECT order_value FROM orders WHERE country_code = :c AND order_id = :o",
                               c=key[0], o=key[1])
        batch.orders.loc[batch.orders.index[0], "order_value"] = 123456.0
        report = load_cleaned_batch(self.engine, batch, "conflict")
        self.assertEqual(report["orders"]["rejected"], 1)
        self.assertEqual(self.scalar("SELECT order_value FROM orders WHERE country_code = :c "
                                     "AND order_id = :o", c=key[0], o=key[1]), original)
        self.assertIn("rejected", self.scalar("SELECT message FROM batch_runs WHERE batch_id = 'conflict'"))

    def test_5_failed_load_is_rolled_back_and_marked_failed(self):
        batch = cleaned("practice_unmatched")
        batch.labels.loc[batch.labels.index[0], "is_fraud"] = 7        # breaks the 0/1 check
        with self.assertRaises(Exception):
            load_cleaned_batch(self.engine, batch, "broken")
        counts = rds_counts(self.engine, "broken")
        self.assertEqual(counts["status"], "failed")
        self.assertEqual(counts["orders"] + counts["labels"] + counts["customer_snapshots"], 0)

    def test_6_orphans_are_stored_but_not_in_labelled_orders(self):
        expected = MANIFEST["practice_unmatched"]["expected_joins"]
        load_cleaned_batch(self.engine, cleaned("practice_unmatched"), "unmatched")
        counts = rds_counts(self.engine, "unmatched")
        rows = MANIFEST["practice_unmatched"]["rows"]
        self.assertEqual(counts["orders"], rows["orders"])
        self.assertEqual(counts["labels"], rows["labels"])
        self.assertEqual(counts["labels_without_snapshot"], expected["labels_without_customers"])
        self.assertLess(counts["labelled_orders"], rows["orders"])

    def test_7_rerun_keeps_load_time_so_fallback_uses_newest_snapshot(self):
        # Review case: load A -> B -> rerun A. A later label for a customer who is not in
        # that later batch must link to B's snapshot (the newest), not to the rerun A.
        base = cleaned("practice_valid")
        pair = base.labels.merge(base.orders[["country_code", "order_id"]]).merge(
            base.customers[["country_code", "customer_id"]]).iloc[0]
        customer = base.customers[(base.customers["country_code"] == pair.country_code)
                                  & (base.customers["customer_id"] == pair.customer_id)]
        empty_orders, empty_labels = base.orders.iloc[0:0], base.labels.iloc[0:0]
        snapshot_only = replace(base, customers=customer, orders=empty_orders, labels=empty_labels)

        def started(batch_id):
            return self.scalar("SELECT started_at FROM batch_runs WHERE batch_id = :b", b=batch_id)

        load_cleaned_batch(self.engine, snapshot_only, "t7_a")
        time.sleep(1.1)                       # DATETIME keeps whole seconds
        load_cleaned_batch(self.engine, snapshot_only, "t7_b")
        first_start = started("t7_a")
        time.sleep(1.1)
        load_cleaned_batch(self.engine, snapshot_only, "t7_a")          # rerun
        self.assertEqual(started("t7_a"), first_start)
        self.assertLess(started("t7_a"), started("t7_b"))

        time.sleep(1.1)
        is_order = (base.orders["country_code"] == pair.country_code) & (base.orders["order_id"] == pair.order_id)
        is_label = (base.labels["country_code"] == pair.country_code) & (base.labels["order_id"] == pair.order_id)
        new_order = base.orders[is_order].assign(order_id="t7new00001")
        new_label = base.labels[is_label].assign(order_id="t7new00001")
        later = replace(base, customers=base.customers.iloc[0:0], orders=new_order, labels=new_label)
        load_cleaned_batch(self.engine, later, "t7_c")
        self.assertEqual(self.scalar(
            "SELECT snapshot_batch_id FROM labels WHERE country_code = :c AND order_id = 't7new00001'",
            c=pair.country_code), "t7_b")

    def test_8_load_times_use_one_clock(self):
        # started_at and finished_at both come from MySQL (UTC), so durations make sense.
        rows = self.scalar(
            "SELECT COUNT(*) FROM batch_runs WHERE finished_at IS NOT NULL AND ("
            " TIMESTAMPDIFF(SECOND, started_at, finished_at) NOT BETWEEN 0 AND 900"
            " OR ABS(TIMESTAMPDIFF(MINUTE, finished_at, CURRENT_TIMESTAMP)) > 30)")
        self.assertEqual(rows, 0)
        self.assertGreater(self.scalar("SELECT COUNT(*) FROM batch_runs WHERE finished_at IS NOT NULL"), 0)


if __name__ == "__main__":
    unittest.main()

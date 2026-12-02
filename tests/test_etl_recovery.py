"""PBI-38 part 2 (#238): RDS and MLflow outages, failure after the RDS commit, and safe reruns.

Runs the real stages the way the one-command ETL (PBI-37) chains them:
    load_new_batch()  ->  retrain + MLflow log_model()  ->  record_post_load()
in a throwaway schema `spbuy_etl38_test` (created from sql/schema.sql, dropped at the end).
The real `spbuy` schema is never touched. Skipped when .env is missing or RDS cannot be reached.

Every test records one row of the test matrix (stage, expected/actual state, database
changes, task status, message). Set ETL_MATRIX_OUT=<file.csv> to save them as evidence.

The tests run in number order and share one schema, like one ETL history. test_4 reruns the
batch that test_3 left committed with retraining pending, so run the whole module, not
`-k test_4` on its own.
"""

import csv
import hashlib
import json
import os
import socket
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import joblib
from sklearn.dummy import DummyClassifier
from sqlalchemy import create_engine, text

from src.config import ConfigError, load_settings
from src.db.load import batch_state, load_new_batch, rds_counts, record_post_load
from src.ml.tracking import TrackingError, log_model
from src.ml.training_contract import CONTRACT_VERSION
from tests.test_load import schema_statements
from tests.test_loader import fail_on_call

TEST_SCHEMA = "spbuy_etl38_test"
BATCHES = Path(__file__).resolve().parent / "fixtures" / "batches"
MANIFEST = json.loads((BATCHES / "manifest.json").read_text())["batches"]
MATRIX = []


def unused_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def trained_result(folder):
    """A finished training result in the shared contract shape (tiny model, no real data)."""
    model = DummyClassifier(strategy="most_frequent").fit([[0], [1]], [0, 1])
    path = Path(folder) / "model.joblib"
    joblib.dump(model, path)
    result = {"contract_version": CONTRACT_VERSION, "student_id": "elan", "model_version": "etl38-test",
              "dataset_version": "practice_valid", "status": "success", "demonstration": True,
              "error": None, "artifact": {"path": str(path), "sha256": hashlib.sha256(path.read_bytes()).hexdigest()},
              "metrics": {"precision": 0., "recall": 0., "f1": 0., "true_negatives": 1,
                          "false_positives": 0, "false_negatives": 1, "true_positives": 0},
              "parameters": {"algorithm": "DummyClassifier", "seed": 42}}
    context = {"batch_id": "practice_valid", "execution_id": "etl38-test", "task_id": "elan-test",
               "seconds": 0.1, "protocol_version": "synthetic", "reference_sha256": "a" * 64,
               "selection_reference": "synthetic-selection"}
    return result, context


def tearDownModule():
    out = os.environ.get("ETL_MATRIX_OUT")
    if out and MATRIX:
        with open(out, "a" if Path(out).exists() else "w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(MATRIX[0]))
            if handle.tell() == 0:
                writer.writeheader()
            writer.writerows(MATRIX)


class EtlRecoveryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            cls.settings = load_settings()
        except ConfigError as error:
            raise unittest.SkipTest(f"no RDS settings: {error}")
        assert TEST_SCHEMA != cls.settings.rds_db, "test schema must differ from the real one"
        admin = create_engine(cls.settings.rds_url().set(database=None), connect_args={"connect_timeout": 10})
        try:
            with admin.begin() as connection:
                connection.execute(text(f"DROP DATABASE IF EXISTS {TEST_SCHEMA}"))
                connection.execute(text(f"CREATE DATABASE {TEST_SCHEMA}"))
        except Exception as error:
            admin.dispose()
            raise unittest.SkipTest(f"RDS not reachable: {type(error).__name__}")
        cls.admin = admin
        cls.engine = create_engine(cls.settings.rds_url().set(database=TEST_SCHEMA))
        with cls.engine.begin() as connection:
            for statement in schema_statements():
                connection.execute(text(statement))

    @classmethod
    def tearDownClass(cls):
        cls.engine.dispose()
        with cls.admin.begin() as connection:
            connection.execute(text(f"DROP DATABASE IF EXISTS {TEST_SCHEMA}"))
        cls.admin.dispose()

    def table_rows(self):
        with self.engine.connect() as connection:
            return {t: connection.execute(text(f"SELECT COUNT(*) FROM {t}")).scalar()
                    for t in ("customer_snapshots", "orders", "labels", "batch_runs")}

    def record(self, case, stage, expected, actual, changes, task_status, message):
        MATRIX.append({"case": case, "stage": stage, "expected": expected, "actual": actual,
                       "database_changes": changes, "task_status": task_status, "message": message[:160]})

    def retrain_and_log(self, folder, tracking_uri):
        """Post-commit step as PBI-37 runs it; returns (state, detail) to record."""
        result, context = trained_result(folder)
        with mock.patch.dict(os.environ, {"MLFLOW_TRACKING_URI": tracking_uri,
                                          "MLFLOW_HTTP_REQUEST_TIMEOUT": "5"}):
            try:
                receipt = log_model(result, context)
                return "done", receipt["run_id"]
            except TrackingError as error:
                return "failed", str(error)

    # --- R01: RDS down before the load -------------------------------------------------

    def test_1_rds_outage_before_load_writes_nothing_and_fails(self):
        before = self.table_rows()
        down = create_engine(self.settings.rds_url().set(host="rds-unreachable.invalid", database=TEST_SCHEMA),
                             connect_args={"connect_timeout": 5})
        started = time.perf_counter()
        with self.assertRaises(Exception) as caught:
            load_new_batch(down, BATCHES, "practice_dirty")
        seconds = time.perf_counter() - started
        down.dispose()
        message = f"{type(caught.exception).__name__}: {str(caught.exception).splitlines()[0]}"
        self.assertNotIn(self.settings.rds_password, str(caught.exception), "error must not leak the password")
        self.assertEqual(self.table_rows(), before, "nothing may be written")
        self.assertEqual(batch_state(self.engine, "practice_dirty"), (None, None))
        self.assertLess(seconds, 60, "must fail, not hang")
        self.record("R01 RDS unreachable before load", "load", "fails, nothing written, no success",
                    f"raised {type(caught.exception).__name__} in {seconds:.1f} s; no batch_runs row",
                    "none", "error raised (exit != 0)", message)

    # --- R02: failure in the middle of the load transaction ---------------------------

    def test_2_failure_during_load_rolls_back_everything(self):
        before = self.table_rows()
        with mock.patch("src.db.load._insert_new", side_effect=fail_on_call(2)):
            with self.assertRaises(RuntimeError):
                load_new_batch(self.engine, BATCHES, "practice_invalid_rows")
        after = self.table_rows()
        for table in ("customer_snapshots", "orders", "labels"):
            self.assertEqual(after[table], before[table], f"{table} must be rolled back")
        status, message = batch_state(self.engine, "practice_invalid_rows")
        self.assertEqual(status, "failed")
        self.record("R02 failure during the load", "load", "all rows rolled back, batch 'failed'",
                    f"batch_runs status '{status}', data tables unchanged", "batch_runs row only",
                    "error raised (exit != 0)", message or "")

    # --- R03 + R05: committed load, then MLflow down -----------------------------------

    def test_3_mlflow_outage_after_commit_is_recorded_not_hidden(self):
        report, counts = load_new_batch(self.engine, BATCHES, "practice_valid")
        expected_orders = MANIFEST["practice_valid"]["rows"]["orders"]
        self.assertEqual({c["table"]: c["inserted"] for c in counts}["orders"], expected_orders)
        with tempfile.TemporaryDirectory() as folder:
            started = time.perf_counter()
            state, detail = self.retrain_and_log(folder, f"http://127.0.0.1:{unused_port()}")
            seconds = time.perf_counter() - started
        self.assertEqual((state, detail), ("failed", "MODEL_LOGGING_OR_READBACK_FAILED"))
        self.assertLess(seconds, 60, "MLflow outage must fail, not hang")
        record_post_load(self.engine, "practice_valid", "retrain_and_log", state, detail)
        status, message = batch_state(self.engine, "practice_valid")
        self.assertEqual(status, "loaded", "the committed rows are kept")
        self.assertIn("post_load retrain_and_log: failed (MODEL_LOGGING_OR_READBACK_FAILED)", message)
        self.assertNotIn("retrain_and_log: done", message)
        self.assertEqual(rds_counts(self.engine, "practice_valid")["orders"], expected_orders)
        self.record("R03/R05 MLflow down after the RDS commit", "retrain + log (after commit)",
                    "rows kept; post-load step recorded as failed, never as success",
                    f"status 'loaded' + 'retrain_and_log: failed' in {seconds:.1f} s",
                    f"{expected_orders} orders committed", "post-load failed (exit != 0)", message.splitlines()[-1])

    # --- R04: safe rerun after the post-commit failure --------------------------------

    def test_4_rerun_inserts_nothing_then_completes(self):
        before = rds_counts(self.engine, "practice_valid")
        report, counts = load_new_batch(self.engine, BATCHES, "practice_valid")
        self.assertEqual({c["table"]: c["inserted"] for c in counts},
                         {"customer_snapshots": 0, "orders": 0, "labels": 0}, "rerun must not duplicate")
        self.assertEqual(rds_counts(self.engine, "practice_valid"), before)
        status, message = batch_state(self.engine, "practice_valid")
        self.assertIn("retrain_and_log: pending", message)
        # MLflow is back: log for real to the shared server's integration-test experiment.
        uri = self.settings.mlflow_tracking_uri or ""
        if not uri.startswith("http"):
            self.skipTest("MLFLOW_TRACKING_URI not set; the real logging step cannot run")
        with tempfile.TemporaryDirectory() as folder:
            state, detail = self.retrain_and_log(folder, uri)
        if detail == "MODEL_LOGGING_OR_READBACK_FAILED":
            self.skipTest("shared MLflow server is down; rerun when it is up")
        self.assertEqual(state, "done", detail)
        record_post_load(self.engine, "practice_valid", "retrain_and_log", state, f"run {detail}")
        status, message = batch_state(self.engine, "practice_valid")
        self.assertEqual(status, "loaded")
        self.assertTrue(message.splitlines()[-1].startswith("post_load retrain_and_log: done"))
        self.record("R04 rerun after the post-commit failure", "load + retrain + log",
                    "0 new rows, then post-load step done",
                    "inserted 0/0/0; real MLflow log verified; 'retrain_and_log: done'", "none (no duplicates)",
                    "success only after the post-load step", message.splitlines()[-1])

    # --- R06: repeated batch into RDS ---------------------------------------------------

    def test_5_repeated_batch_inserts_only_new_rows_once(self):
        report, counts = load_new_batch(self.engine, BATCHES, "practice_repeat")
        inserted = {c["table"]: c["inserted"] for c in counts}
        planted = MANIFEST["practice_repeat"]["planted"]
        self.assertEqual(inserted["orders"], planted["new_orders"])
        again = {c["table"]: c["inserted"] for c in load_new_batch(self.engine, BATCHES, "practice_repeat")[1]}
        self.assertEqual(again, {"customer_snapshots": 0, "orders": 0, "labels": 0})
        self.record("R06 repeated batch into RDS", "load", f"only the {planted['new_orders']} new orders, once",
                    f"first run {inserted['orders']} new orders; rerun 0/0/0", f"{inserted['orders']} orders",
                    "success", "rerun inserted nothing")


if __name__ == "__main__":
    unittest.main()

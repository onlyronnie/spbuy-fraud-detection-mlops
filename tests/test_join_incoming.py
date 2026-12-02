"""PBI-30: join incoming practice batches (PBI-47) and build model inputs without fitting.

Expected orphan counts come from tests/fixtures/batches/manifest.json. No RDS or network needed.
"""
import json
import shutil
import tempfile
import unittest
from pathlib import Path

import numpy as np
import pandas as pd
from pandas.testing import assert_frame_equal, assert_series_equal

from src.data.join import ORDER_KEY, join_labelled_orders
from src.db.load import COLUMNS as RDS_COLUMNS
from src.etl.clean_incoming import ReconciliationError, clean_incoming
from src.etl.join_incoming import INPUT_COLUMNS, join_incoming, main, model_inputs, reconcile_join

BATCHES = Path(__file__).resolve().parent / "fixtures" / "batches"
MANIFEST = json.loads((BATCHES / "manifest.json").read_text())["batches"]


def run(batch_id, data_dir=BATCHES, out_dir=None):
    cleaned, _, _ = clean_incoming(data_dir, batch_id)
    return cleaned, join_incoming(cleaned, batch_id, out_dir)


def report(result):
    return dict(zip(result.report["check"], result.report["rows"]))


def by_key(frame):
    return frame.sort_values(ORDER_KEY).reset_index(drop=True)


class JoinReferenceTests(unittest.TestCase):
    """T01: join through labels on the D-01 keys and report orphans and conflicts."""

    def test_unmatched_batch_reports_the_planted_orphans(self):
        _, result = run("practice_unmatched")
        expected = MANIFEST["practice_unmatched"]["expected_joins"]
        counts = report(result)
        for check in ["orders_without_labels", "labels_without_orders", "labels_without_customers"]:
            self.assertEqual(counts[check], expected[check], check)
        # every reported row carries its composite key: country + order ID or customer ID
        refs = result.references
        self.assertTrue(refs["country_code"].notna().all())
        self.assertTrue((refs["order_id"].notna() | refs["customer_id"].notna()).all())

    def test_country_conflicts_match_the_cleaner_and_are_not_joined_by_id(self):
        cleaned, result = run("practice_unmatched")
        conflicts = result.references[result.references["kind"].eq("conflict")]
        logged = cleaned.log[cleaned.log["rule"].str.endswith("country_mismatch")]["rows"].sum()
        self.assertEqual(len(conflicts), logged)       # same count the PBI-04 join checks logged
        self.assertGreater(len(conflicts), 0)
        planted = conflicts["order_id"].dropna().unique()
        self.assertFalse(result.labelled["order_id"].isin(planted).any())

    def test_conflicting_duplicate_label_is_reported_and_its_order_has_no_label(self):
        _, result = run("practice_invalid_rows")
        refs = result.references
        duplicates = refs[refs["reason"].str.startswith("conflicting duplicate key")]
        self.assertEqual(len(duplicates), 2)           # manifest: one conflicting pair
        self.assertTrue(duplicates["kind"].eq("conflict").all())
        order_id = duplicates["order_id"].iloc[0]
        orphan = refs[refs["reason"].eq("order has no label")]
        self.assertIn(order_id, orphan["order_id"].tolist())

    def test_clean_batch_has_no_references(self):
        _, result = run("practice_valid")
        self.assertTrue(result.references.empty)
        self.assertEqual(report(result)["labelled_orders_out"], MANIFEST["practice_valid"]["rows"]["orders"])


class BusinessAndInputTests(unittest.TestCase):
    """T02: RDS business columns for every cleaned row, deterministic inputs that fit nothing."""

    def test_business_tables_keep_every_cleaned_row_including_orphans(self):
        cleaned, result = run("practice_unmatched")
        for table, columns in RDS_COLUMNS.items():
            self.assertEqual(list(result.business[table].columns), columns)
        self.assertEqual(len(result.business["orders"]), len(cleaned.orders))         # 100
        self.assertEqual(len(result.business["customer_snapshots"]), len(cleaned.customers))
        self.assertLess(len(result.inputs), len(cleaned.orders))                       # orphans not trained on

    def test_inputs_are_only_the_key_and_the_five_pbi06_fields(self):
        _, result = run("practice_dirty")
        self.assertEqual(list(result.inputs.columns), INPUT_COLUMNS)
        for leaking in ["is_fraud", "refund_value", "customer_id", "mobile_verified",
                        "num_associated_customers", "num_orders_last_50days", "order_date"]:
            self.assertNotIn(leaking, result.inputs.columns)

    def test_a_rows_inputs_do_not_depend_on_the_other_rows(self):
        """Any fitted scaler, encoder, imputer or learned threshold would change these values."""
        _, small = run("practice_valid")
        _, large = run("practice_perf")
        together = model_inputs(pd.concat([small.labelled, large.labelled], ignore_index=True))
        alone = small.inputs.reset_index(drop=True)
        assert_frame_equal(together.iloc[:len(alone)].reset_index(drop=True), alone)
        one_by_one = pd.concat([model_inputs(small.labelled.iloc[[i]]) for i in range(10)])
        assert_frame_equal(one_by_one.reset_index(drop=True), alone.iloc[:10])

    def test_missing_stays_missing_and_new_categories_pass_through(self):
        _, result = run("practice_dirty")
        self.assertGreaterEqual(result.inputs["order_value_per_item"].isna().sum(),
                                MANIFEST["practice_dirty"]["planted"]["num_items_missing"])
        labelled = result.labelled.copy()
        labelled.loc[labelled.index[0], "payment_method"] = "never_seen_wallet"
        inputs = model_inputs(labelled)
        self.assertEqual(inputs["payment_method"].iloc[0], "never_seen_wallet")  # no vocabulary
        self.assertFalse(np.isinf(inputs["order_value_per_item"].dropna()).any())

    def test_source_frames_are_not_changed(self):
        cleaned, _, _ = clean_incoming(BATCHES, "practice_dirty")
        before = cleaned.orders.copy()
        join_incoming(cleaned, "practice_dirty")
        assert_frame_equal(cleaned.orders, before)


class ReconcileAndRepeatTests(unittest.TestCase):
    """T03: counts add up for every join step; repeated inputs give equivalent results."""

    def test_every_check_adds_up_on_every_batch(self):
        for batch in ["practice_valid", "practice_dirty", "practice_invalid_rows",
                      "practice_unmatched", "practice_repeat"]:
            with self.subTest(batch=batch):
                _, result = run(batch)
                self.assertTrue(result.reconciliation["ok"].all())
                self.assertEqual(len(result.reconciliation), 7)

    def test_broken_counts_stop_the_batch(self):
        cleaned, result = run("practice_valid")
        joined = join_labelled_orders(cleaned.customers, cleaned.orders, cleaned.labels)
        with self.assertRaises(ReconciliationError) as caught:
            reconcile_join(cleaned, joined, result.business, result.inputs.iloc[1:], "practice_valid")
        self.assertIn("model input rows", str(caught.exception))

    def test_running_the_same_batch_twice_gives_identical_results(self):
        _, first = run("practice_repeat")
        _, second = run("practice_repeat")
        assert_frame_equal(first.inputs, second.inputs)
        assert_frame_equal(first.labelled, second.labelled)
        assert_frame_equal(first.references, second.references)
        self.assertEqual(first.fingerprint, second.fingerprint)

    def test_same_records_in_another_file_order_give_the_same_fingerprint(self):
        folder = Path(tempfile.mkdtemp())
        try:
            for name in ["customers", "orders", "labels"]:
                frame = pd.read_csv(BATCHES / f"{name}_practice_valid.csv", dtype="string",
                                    keep_default_na=False)
                frame.iloc[::-1].to_csv(folder / f"{name}_reversed.csv", index=False)
            _, original = run("practice_valid")
            _, reversed_ = run("reversed", data_dir=folder)
            self.assertEqual(original.fingerprint, reversed_.fingerprint)
            assert_frame_equal(by_key(original.inputs), by_key(reversed_.inputs))
        finally:
            shutil.rmtree(folder)

    def test_resent_orders_get_the_same_inputs_as_the_first_time(self):
        _, first = run("practice_valid")
        _, repeat = run("practice_repeat")
        both = first.inputs.merge(repeat.inputs, on=ORDER_KEY, suffixes=("_first", "_repeat"))
        self.assertEqual(len(both), MANIFEST["practice_repeat"]["planted"]["orders_already_in_practice_valid"])
        for column in INPUT_COLUMNS[2:]:
            assert_series_equal(both[f"{column}_first"], both[f"{column}_repeat"], check_names=False)

    def test_cli_saves_the_logs_with_the_batch_id_and_stops_a_fatal_batch(self):
        folder = Path(tempfile.mkdtemp())
        try:
            self.assertEqual(main(["--data-dir", str(BATCHES), "--batch-id", "practice_unmatched",
                                   "--out-dir", str(folder)]), 0)
            saved = folder / "practice_unmatched"
            for name in ["join_report", "join_references", "join_reconciliation", "model_inputs"]:
                frame = pd.read_csv(saved / f"{name}.csv")
                self.assertTrue(frame["batch_id"].eq("practice_unmatched").all(), name)
            self.assertEqual(main(["--data-dir", str(BATCHES), "--batch-id", "practice_missing_column",
                                   "--out-dir", str(folder)]), 1)
            self.assertFalse((folder / "practice_missing_column").exists())
        finally:
            shutil.rmtree(folder)


if __name__ == "__main__":
    unittest.main()

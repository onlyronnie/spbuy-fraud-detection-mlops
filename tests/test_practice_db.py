"""PBI-44 T01: safety checks for the spbuy_test practice copy. No RDS needed."""
import re
import unittest
from unittest import mock

from src.config import ConfigError
from src.db import practice_db


class PracticeDbSafetyTests(unittest.TestCase):
    def test_target_can_never_be_the_real_database(self):
        for source, target in [("spbuy", "spbuy"), ("spbuy", "prod"), ("spbuy", "SPBUY_TEST"),
                               ("spbuy", "spbuy_test`; DROP DATABASE spbuy; --")]:
            with self.subTest(target=target), self.assertRaises(ConfigError):
                practice_db.check_names(source, target)
        practice_db.check_names("spbuy", "spbuy_test")          # allowed

    def test_schema_statements_skip_create_database_and_use(self):
        statements = practice_db.schema_statements()
        self.assertFalse([s for s in statements if re.match(r"(CREATE\s+DATABASE|USE)\b", s, re.I)])
        tables = [re.search(r"CREATE TABLE IF NOT EXISTS (\w+)", s).group(1)
                  for s in statements if s.startswith("CREATE TABLE")]
        self.assertEqual(sorted(tables), sorted(practice_db.TABLES))
        self.assertTrue(any(s.startswith(f"CREATE OR REPLACE VIEW {practice_db.VIEW}")
                            for s in statements))

    def test_copy_order_puts_parents_before_children(self):
        order = {table: i for i, table in enumerate(practice_db.TABLES)}
        for statement in practice_db.schema_statements():
            match = re.search(r"CREATE TABLE IF NOT EXISTS (\w+)", statement)
            if not match:
                continue
            for parent in re.findall(r"REFERENCES (\w+)", statement):
                with self.subTest(child=match.group(1), parent=parent):
                    self.assertLess(order[parent], order[match.group(1)])

    def test_drop_needs_the_name_typed_before_connecting(self):
        for arguments, target in [
            (["drop"], "spbuy_test"),
            (["drop", "--target", "spbuy_test_elan"], "spbuy_test_elan"),
            (["drop", "--confirm", "spbuy_test_elan"], "spbuy_test"),
        ]:
            with (
                self.subTest(arguments=arguments),
                mock.patch.object(practice_db, "load_settings") as settings,
                mock.patch.object(practice_db, "server_engine") as engine,
            ):
                with self.assertRaises(SystemExit) as stop:
                    practice_db.main(arguments)
                settings.assert_not_called()
                engine.assert_not_called()
                self.assertIn(
                    f"python -m src.db.practice_db drop --target {target} --confirm {target}",
                    str(stop.exception),
                )

    def test_bad_target_stops_before_reading_settings(self):
        with mock.patch.object(practice_db, "load_settings") as settings:
            with self.assertRaises(SystemExit):
                practice_db.main(["create", "--target", "spbuy"])
            settings.assert_not_called()


if __name__ == "__main__":
    unittest.main()

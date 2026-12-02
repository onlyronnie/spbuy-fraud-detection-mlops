import sqlite3
from datetime import date, timedelta
from pathlib import Path
import tempfile
import unittest
from unittest.mock import MagicMock, patch

import pandas as pd
from sqlalchemy.exc import OperationalError

from src.db.connection import DatabaseError

from src.analytics.shajesh.analysis import (
    COUNTS, DIMENSIONS, QUERY, read_current, summarise, supported_results, write_analysis)


class AnalyticsTests(unittest.TestCase):
    def setUp(self):
        self.connection = sqlite3.connect(':memory:')
        self.addCleanup(self.connection.close)
        self.connection.create_function('DATEDIFF', 2, lambda a, b:
            None if a is None or b is None else (date.fromisoformat(a[:10]) - date.fromisoformat(b[:10])).days)
        self.connection.execute("""
            CREATE TABLE labelled_orders(country_code, collect_type, order_date,
               first_order_datetime, num_associated_customers, order_value,
               num_orders_last_50days, is_fraud)
        """)

    def test_boundaries_and_invalids_reconcile_in_all_three_analyses(self):
        first = '2026-01-01 15:00:00'
        rows = [
            ('PK', 'delivery', '2026-01-01', first, 0, 0, 0, 0),
            ('PK', 'delivery', '2026-01-02', first, 1, 2, 1, 1),
            ('PK', 'delivery', '2026-01-08', first, 2, 5, 5, 0),
            ('PK', 'delivery', '2026-01-09', first, 5, 10, 6, 1),
            ('PK', 'pickup', '2026-01-31', first, 6, 20, 10, 0),
            ('MY', 'pickup', '2026-02-01', first, 1.2, 50, 11, 1),
            ('MY', 'pickup', '2026-04-01', first, -1, -1, -1, 0),
            ('MY', 'pickup', '2026-04-02', first, None, None, None, None),
            ('MY', '', '2025-12-31', first, 0, 1.99, 3, 0),
            ('MY', None, None, first, 0, 1, 0.5, 0),
        ]
        self.connection.executemany('INSERT INTO labelled_orders VALUES (?,?,?,?,?,?,?,?)', rows)
        groups = pd.read_sql_query(QUERY, self.connection)
        def pairs(columns):
            return set(groups[columns].itertuples(index=False, name=None))
        self.assertIn(('0', '<2'), pairs(['tenure', 'value_sgd']))
        self.assertIn(('1–7', '2–<5'), pairs(['tenure', 'value_sgd']))
        self.assertIn(('8–30', '10–<20'), pairs(['tenure', 'value_sgd']))
        self.assertIn(('31–90', '50+'), pairs(['tenure', 'value_sgd']))
        self.assertIn(('91+', 'Missing'), pairs(['tenure', 'value_sgd']))
        self.assertIn(('Missing', 'Negative'), pairs(['collection', 'tenure']))
        self.assertIn(('Invalid', '11+'), pairs(['associated', 'frequency']))
        expected = {'orders': 10, 'fraud': 3, 'invalid_labels': 1}
        with tempfile.TemporaryDirectory() as folder:
            for name, dimensions in DIMENSIONS.items():
                table = summarise(groups, dimensions)
                self.assertEqual(table[COUNTS].sum().to_dict(), expected)
                self.assertTrue(table['sparse'].all())
                write_analysis(groups, expected, folder, name)
                self.assertTrue((Path(folder) / f'{name}.png').is_file())

    def test_99_is_sparse_100_is_not_and_invalid_labels_leave_rate_denominator(self):
        groups = pd.DataFrame([
            {'country': 'PK', 'tenure': '0', 'orders': 99, 'fraud': 10, 'invalid_labels': 0},
            {'country': 'PK', 'tenure': '1–7', 'orders': 100, 'fraud': 19, 'invalid_labels': 5},
        ])
        table = summarise(groups, ['country', 'tenure'])
        self.assertEqual(table['sparse'].tolist(), [True, False])
        self.assertAlmostEqual(table.fraud_rate.iloc[1], 0.20)

    def test_result_preview_preserves_denominators_and_excludes_diagnostic_groups(self):
        groups = pd.DataFrame([
            dict(country='PK', tenure='0', orders=150, fraud=120, invalid_labels=0),
            dict(country='BD', tenure='0', orders=100, fraud=45, invalid_labels=10),
            dict(country='MY', tenure='Missing', orders=500, fraud=490, invalid_labels=0),
            dict(country='PH', tenure='0', orders=99, fraud=98, invalid_labels=0),
            dict(country='TH', tenure='0', orders=100, fraud=0, invalid_labels=100),
        ])
        table = summarise(groups, ['country', 'tenure'])
        result = supported_results(table, ['country', 'tenure'])
        self.assertEqual([row['country'] for row in result], ['PK', 'BD'])
        self.assertEqual(result[1]['orders'], 100)
        self.assertEqual(result[1]['valid_labels'], 90)
        self.assertEqual(result[1]['fraud'], 45)
        self.assertEqual(result[1]['fraud_rate'], .5)
        self.assertEqual(table.orders.sum(), 949)

    def test_prefect_task_logs_actual_group_result(self):
        from src.analytics.shajesh.prefect_flow import save_analysis
        stats = {'supported_results': [{'country': 'PK', 'tenure': '0', 'orders': 150,
                  'fraud': 120, 'valid_labels': 150, 'fraud_rate': .8}]}
        with patch('src.analytics.shajesh.prefect_flow.write_analysis', return_value=stats), \
             patch('src.analytics.shajesh.prefect_flow.get_run_logger') as logger:
            self.assertEqual(save_analysis.fn(None, None, 'outputs', 'tenure-country'), stats)
        lines = ' '.join(str(call) for call in logger.return_value.info.call_args_list)
        self.assertIn('supported group', lines)
        self.assertIn('"fraud": 120', lines)
        self.assertIn('"valid_labels": 150', lines)
        self.assertIn('"country": "PK"', lines)


    def test_calendar_and_sgd_boundaries_keep_group_counts_and_labels_aligned(self):
        origin = date(2026, 1, 1)
        labels = [
            # offset, associations, value, frequency, fraud, expected bands
            (-1, 0, 1.99, 0, 0, ('Negative', '0', '<2', '0')),
            (0, 1, 2, 1, 1, ('0', '1', '2–<5', '1')),
            (7, 2, 4.99, 2, 0, ('1–7', '2–5', '2–<5', '2–5')),
            (8, 5, 5, 5, 1, ('8–30', '2–5', '5–<10', '2–5')),
            (30, 6, 9.99, 6, 0, ('8–30', '6+', '5–<10', '6–10')),
            (31, 1.5, 10, 10, 1, ('31–90', 'Invalid', '10–<20', '6–10')),
            (90, -1, 20, 11, 0, ('31–90', 'Invalid', '20–<50', '11+')),
            (91, None, 50, -1, 1, ('91+', 'Missing', '50+', 'Invalid')),
            (None, 1, -1, None, None, ('Missing', '1', 'Invalid', 'Missing')),
        ]
        rows, expected = [], {}
        for country in ('MY', 'PK'):
            for offset, associated, value, frequency, fraud, bands in labels:
                order = (origin + timedelta(days=offset)).isoformat() if offset is not None else None
                rows.append((country, 'pickup', order, origin.isoformat() + ' 15:00:00',
                             associated, value, frequency, fraud))
                expected[(country, *bands)] = (1, int(fraud == 1), int(fraud is None))
        self.connection.executemany('INSERT INTO labelled_orders VALUES (?,?,?,?,?,?,?,?)', rows)
        result = pd.read_sql_query(QUERY, self.connection)
        keys = ['country', 'tenure', 'associated', 'value_sgd', 'frequency']
        observed = {tuple(row[:5]): tuple(row[5:]) for row in
                    result[keys + COUNTS].itertuples(index=False, name=None)}
        self.assertEqual(observed, expected)
        self.assertEqual(result[COUNTS].sum().to_dict(), {'orders': 18, 'fraud': 8, 'invalid_labels': 2})

    def test_database_driver_details_are_sanitized_and_engine_is_disposed(self):
        engine = MagicMock()
        engine.connect.side_effect = OperationalError(
            'PRIVATE_SQL', {'password': 'PRIVATE_PARAMETER'}, RuntimeError(2003, 'PRIVATE_DRIVER_DETAIL'))
        with patch('src.analytics.shajesh.analysis.get_engine', return_value=engine):
            with self.assertRaisesRegex(DatabaseError, r'MySQL 2003.*cannot reach') as caught:
                read_current()
        self.assertNotIn('PRIVATE_', str(caught.exception))
        self.assertTrue(caught.exception.__suppress_context__)
        engine.dispose.assert_called_once()

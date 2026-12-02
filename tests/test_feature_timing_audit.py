"""Source-version validation must remain active under optimized Python."""

import hashlib
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from scripts.audit_feature_timing import verify_source_hashes


class TimingSourceTests(unittest.TestCase):
    def test_matching_version_and_changed_source(self):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / 'orders_base.csv'
            source.write_bytes(b'original')
            hashes = {'orders': hashlib.sha256(b'original').hexdigest()}
            verify_source_hashes(folder, hashes)
            source.write_bytes(b'changed')
            with self.assertRaisesRegex(ValueError, 'SHA-256 mismatch for orders_base.csv'):
                verify_source_hashes(folder, hashes)

    def test_missing_file_names_the_source(self):
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaisesRegex(ValueError, 'Cannot read source file orders_base.csv'):
                verify_source_hashes(folder, {'orders': 'unused'})

    def test_optimized_cli_rejects_wrong_version_before_loading(self):
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / 'customers_base.csv').write_bytes(b'wrong version')
            result = subprocess.run(
                [sys.executable, '-O', '-m', 'scripts.audit_feature_timing',
                 '--data-dir', folder], capture_output=True, text=True,
                cwd=Path(__file__).resolve().parents[1], timeout=30,
            )
            self.assertEqual(result.returncode, 2)
            self.assertIn('SHA-256 mismatch for customers_base.csv', result.stderr)
            self.assertNotIn('Traceback', result.stderr)
            self.assertEqual(result.stdout, '')


if __name__ == '__main__':
    unittest.main()

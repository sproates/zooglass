"""Exercise explicitly prepared service artifacts; never build or download."""
import os
from pathlib import Path
import tempfile
import unittest

from service_checks import run_checks


class PreparedServiceTests(unittest.TestCase):
    def test_extracted_examples_restart_and_startup_failures(self):
        root = Path(os.environ.get('ZOOGLASS_COMBINED_CANDIDATE',
                                  Path(__file__).resolve().parents[1] / 'target/coordinated-candidate')).resolve()
        with tempfile.TemporaryDirectory() as temporary:
            report = run_checks(root, Path(temporary))
        self.assertEqual([check['name'] for check in report],
                         ['orders', 'sales', 'sales-restart', 'invalid-configuration',
                          'occupied-port', 'unusable-storage'])
        self.assertTrue(all(check['status'] == 'passed' for check in report))


if __name__ == '__main__':
    unittest.main()

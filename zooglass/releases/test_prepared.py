"""Exercise an explicitly prepared real service outside the checkout; never build."""
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import time
import unittest
from urllib.request import ProxyHandler, build_opener

from candidate import verify


class PreparedServiceTests(unittest.TestCase):
    def test_verified_distribution_starts_reports_health_and_stops(self):
        root = Path(os.environ.get('ZOOGLASS_COMBINED_CANDIDATE',
                                    Path(__file__).resolve().parents[1] / 'target/coordinated-candidate')).resolve()
        if not root.is_dir():
            self.fail('Missing prepared candidate; run releases/prepare_candidate.py explicitly')
        manifest = verify(root / 'combined', root / 'first', root / 'second')
        artifact = root / 'combined' / manifest['service']['file']
        with tempfile.TemporaryDirectory() as temporary:
            log = Path(temporary) / 'service.log'
            with log.open('wb') as output:
                process = subprocess.Popen(['java', '--enable-native-access=ALL-UNNAMED', '-jar', str(artifact),
                                            '--server.address=127.0.0.1', '--server.port=0'],
                                           cwd=temporary, stdout=output, stderr=subprocess.STDOUT)
                try:
                    deadline = time.monotonic() + 60
                    port = None
                    while time.monotonic() < deadline:
                        text = log.read_text(errors='replace')
                        match = re.search(r'Tomcat started on port (\d+)', text)
                        if match:
                            port = int(match.group(1))
                            break
                        if process.poll() is not None:
                            self.fail('Service exited during startup:\n' + text[-5000:])
                        time.sleep(0.05)
                    self.assertIsNotNone(port, 'Service startup deadline expired:\n' + log.read_text()[-5000:])
                    with build_opener(ProxyHandler({})).open(f'http://127.0.0.1:{port}/actuator/health', timeout=5) as response:
                        self.assertEqual(json.load(response)['status'], 'UP')
                    process.terminate()
                    process.wait(timeout=15)
                    self.assertIn(process.returncode, (0, 143, -15))
                finally:
                    if process.poll() is None:
                        process.kill()
                        process.wait(timeout=10)


if __name__ == '__main__':
    unittest.main()

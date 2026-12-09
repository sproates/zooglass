"""Exercise an explicitly prepared service archive outside the checkout; never build."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import time
import unittest
from urllib.request import ProxyHandler, build_opener
from zipfile import ZipFile

from distribution import verify
from notices import checked_entries


@contextmanager
def running_service(artifact, directory, configuration, database=None):
    command = ['java', '--enable-native-access=ALL-UNNAMED', '-jar', str(artifact),
               '--server.address=127.0.0.1', '--server.port=0',
               '--zooglass.config=' + configuration.as_uri()]
    if database:
        command.append('--zooglass.database=' + str(database))
    log = directory / 'service.log'
    with log.open('wb') as output:
        process = subprocess.Popen(command, cwd=directory, stdout=output, stderr=subprocess.STDOUT)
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
                    raise AssertionError('Service exited during startup:\n' + text[-5000:])
                time.sleep(0.05)
            if port is None:
                raise AssertionError('Service startup deadline expired:\n' + log.read_text()[-5000:])
            base = f'http://127.0.0.1:{port}'
            with build_opener(ProxyHandler({})).open(base + '/actuator/health', timeout=5) as response:
                if json.load(response)['status'] != 'UP':
                    raise AssertionError('Service health is not UP')
            yield base
            process.terminate()
            process.wait(timeout=15)
            if process.returncode not in (0, 143, -15):
                raise AssertionError(f'Unexpected shutdown exit code {process.returncode}')
        finally:
            if process.poll() is None:
                process.kill()
                process.wait(timeout=10)


class PreparedServiceTests(unittest.TestCase):
    def test_extracted_orders_and_sqlite_restart_examples(self):
        root = Path(os.environ.get('ZOOGLASS_COMBINED_CANDIDATE',
                                    Path(__file__).resolve().parents[1] / 'target/coordinated-candidate')).resolve()
        if not root.is_dir():
            self.fail('Missing prepared candidate; run releases/prepare_candidate.py explicitly')
        verify(root / 'distribution', root / 'combined', root / 'first', root / 'second')
        candidate = json.loads((root / 'combined/manifest.json').read_text())
        version = candidate['version']
        with tempfile.TemporaryDirectory() as temporary:
            destination = Path(temporary)
            with ZipFile(root / 'distribution' / f'zooglass-{version}-service.zip') as archive:
                checked_entries(archive)
                archive.extractall(destination)
            directory = destination / f'zooglass-{version}'
            artifact = directory / f'zooglass-{version}.jar'
            examples = directory / 'examples'
            state = directory / 'state'; state.mkdir()
            database = state / 'sales.sqlite'
            for mode, config, store in (
                    ('orders', 'orders-memory.json', None),
                    ('sales', 'sales-sqlite.json', database),
                    ('sales-restart', 'sales-sqlite.json', database)):
                with self.subTest(mode=mode), running_service(artifact, directory, examples / config, store) as base:
                    result = subprocess.run(['node', str(examples / 'run-example.mjs'), mode, base],
                                            cwd=directory, capture_output=True, text=True, timeout=30)
                    self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                    snapshot = json.loads(result.stdout)
                    if mode == 'orders':
                        self.assertEqual(snapshot['data']['payment'], {'state': 'paid'})
                    else:
                        self.assertEqual(snapshot['data']['total'], 5)
            self.assertTrue(database.is_file())


if __name__ == '__main__':
    unittest.main()

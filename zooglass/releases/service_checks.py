"""Bounded local checks using an already prepared service archive."""
from contextlib import contextmanager
import json
from pathlib import Path
import re
import socket
import subprocess
import tempfile
import time
from urllib.request import ProxyHandler, build_opener
from zipfile import ZipFile

from distribution import verify
from notices import checked_entries

@contextmanager
def running_service(artifact, directory, configuration, database=None, log=None):
    command = ['java', '--enable-native-access=ALL-UNNAMED', '-jar', str(artifact),
               '--server.address=127.0.0.1', '--server.port=0',
               '--zooglass.config=' + configuration.as_uri()]
    if database:
        command.append('--zooglass.database=' + str(database))
    log = log or directory / 'service.log'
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



def expect_startup_failure(artifact, directory, arguments, expected, log):
    command = ['java', '--enable-native-access=ALL-UNNAMED', '-jar', str(artifact),
               '--server.address=127.0.0.1', *arguments]
    with log.open('wb') as output:
        process = subprocess.Popen(command, cwd=directory, stdout=output, stderr=subprocess.STDOUT)
        try:
            code = process.wait(timeout=60)
        finally:
            if process.poll() is None:
                process.kill()
                process.wait(timeout=10)
    text = log.read_text(errors='replace')
    if code == 0 or expected not in text:
        raise AssertionError('Expected startup failure was not observed: ' + expected + '\n' + text[-5000:])


def run_checks(root, logs):
    root, logs = Path(root), Path(logs)
    verify(root / 'distribution', root / 'combined', root / 'first', root / 'second')
    candidate = json.loads((root / 'combined/manifest.json').read_text())
    results = run_archive_checks(root / 'distribution' / f"zooglass-{candidate['version']}-service.zip",
                                 candidate['version'], logs)
    verify(root / 'distribution', root / 'combined', root / 'first', root / 'second')
    return results


def run_archive_checks(archive_path, version, logs):
    """Exercise a service archive whose authenticity the caller verifies before and after."""
    logs = Path(logs)
    logs.mkdir(parents=True, exist_ok=True)
    results = []
    phase = 'extract'
    try:
        with tempfile.TemporaryDirectory() as temporary:
            destination = Path(temporary)
            with ZipFile(archive_path) as archive:
                checked_entries(archive)
                archive.extractall(destination)
            directory = destination / f'zooglass-{version}'
            artifact = directory / f'zooglass-{version}.jar'
            examples = directory / 'examples'
            state = directory / 'state'; state.mkdir()
            database = state / 'sales.sqlite'
            for phase, config, store in (
                    ('orders', 'orders-memory.json', None),
                    ('sales', 'sales-sqlite.json', database),
                    ('sales-restart', 'sales-sqlite.json', database)):
                with running_service(artifact, directory, examples / config, store, logs / (phase + '.log')) as base:
                    result = subprocess.run(['node', str(examples / 'run-example.mjs'), phase, base],
                                            cwd=directory, capture_output=True, text=True, timeout=30)
                    if result.returncode:
                        raise AssertionError(result.stdout + result.stderr)
                    snapshot = json.loads(result.stdout)
                    expected = ({'order': {'state': 'placed'}, 'payment': {'state': 'paid'},
                                 'delivery': {'state': 'delivered'}} if phase == 'orders' else
                                {'items': [{'birthSequence': 3, 'revision': 1, 'payload': {'amount': 5}}], 'total': 5})
                    if snapshot['data'] != expected:
                        raise AssertionError('Unexpected final example values')
                results.append({'name': phase, 'status': 'passed'})
            phase = 'invalid-configuration'
            config = json.loads((examples / 'orders-memory.json').read_text())
            config['contractVersion'] = 99
            invalid = directory / 'invalid.json'; invalid.write_text(json.dumps(config))
            expect_startup_failure(artifact, directory, ['--server.port=0', '--zooglass.config=' + invalid.as_uri()],
                                   'Runtime requires contractVersion 2', logs / (phase + '.log'))
            results.append({'name': phase, 'status': 'passed'})
            phase = 'occupied-port'
            with socket.socket() as reservation:
                reservation.bind(('127.0.0.1', 0)); reservation.listen(1)
                port = reservation.getsockname()[1]
                expect_startup_failure(artifact, directory, ['--server.port=' + str(port),
                    '--zooglass.config=' + (examples / 'orders-memory.json').as_uri()],
                    'Port ' + str(port) + ' was already in use', logs / (phase + '.log'))
            results.append({'name': phase, 'status': 'passed'})
            phase = 'unusable-storage'
            obstruction = directory / 'not-a-directory'; obstruction.write_text('file')
            expect_startup_failure(artifact, directory, ['--server.port=0',
                '--zooglass.config=' + (examples / 'sales-sqlite.json').as_uri(),
                '--zooglass.database=' + str(obstruction / 'state.sqlite')],
                'Cannot open SQLite database', logs / (phase + '.log'))
            results.append({'name': phase, 'status': 'passed'})
    except Exception as failure:
        raise RuntimeError(f'Local service check failed during {phase}: {failure}') from failure
    return results

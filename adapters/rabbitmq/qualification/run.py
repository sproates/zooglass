#!/usr/bin/env python3
"""Run only prepared client artifacts against a disposable loopback RabbitMQ broker."""
import argparse
import hashlib
import json
from pathlib import Path
import signal
import subprocess
import sys
import time
import uuid

IMAGE = 'rabbitmq@sha256:d74949457982b2e9d353f8c983f6b490b3b19b83c75209761c338df4c886fc52'


def command(args, timeout=15, cwd=None):
    return subprocess.run(args, check=True, capture_output=True, text=True, timeout=timeout, cwd=cwd)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('prepared', type=Path)
    parser.add_argument('--port', type=int, default=15673)
    args = parser.parse_args()
    if not 1024 <= args.port <= 65535:
        parser.error('port must be between 1024 and 65535')
    root = args.prepared.resolve()
    inventory = set()
    for path in root.rglob('*'):
        relative = path.relative_to(root).as_posix()
        if path.is_symlink() or (path.is_dir() and relative not in {'lib', 'classes'}):
            raise ValueError('Unexpected prepared artifact path: ' + relative)
        if path.is_dir():
            continue
        if not path.is_file():
            raise ValueError('Expected a regular prepared artifact: ' + relative)
        if relative != 'manifest.json':
            inventory.add(relative)
    manifest = json.loads((root / 'manifest.json').read_text())
    source_hash = hashlib.sha256(Path(__file__).with_name('ClientProbe.java').read_bytes()).hexdigest()
    if manifest.get('sourceSha256') != source_hash:
        raise ValueError('Prepared source differs; run explicit preparation again')
    if inventory != set(manifest) - {'sourceSha256'}:
        raise ValueError('Prepared artifact inventory differs')
    for relative, expected in manifest.items():
        if relative == 'sourceSha256':
            continue
        path = (root / relative).resolve()
        if not path.is_relative_to(root) or hashlib.sha256(path.read_bytes()).hexdigest() != expected:
            raise ValueError('Prepared artifact identity differs')
    command(['docker', 'image', 'inspect', IMAGE])  # Never pull during a test.
    name = 'zg-rabbit-probe-' + uuid.uuid4().hex[:12]
    create = ['docker', 'create', '--pull=never', '--name', name, '--label',
              'zooglass.task=rabbitmq-client-qualification', '-p', f'127.0.0.1:{args.port}:5672',
              '-e', 'RABBITMQ_DEFAULT_USER=probe', '-e', 'RABBITMQ_DEFAULT_PASS=probe-local-only',
              '-e', 'RABBITMQ_SERVER_ADDITIONAL_ERL_ARGS=+S 2:2']
    try:
        command(create + [IMAGE])
        command(['docker', 'start', name])
        deadline = time.monotonic() + 60
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise RuntimeError('Broker did not become ready within 60 seconds')
            state = command(['docker', 'inspect', '--format', '{{.State.Running}}', name]).stdout.strip()
            if state != 'true':
                logs = command(['docker', 'logs', '--tail', '40', name])
                raise RuntimeError('Broker exited during startup: ' + logs.stdout + logs.stderr)
            try:
                command(['docker', 'exec', '--user', 'rabbitmq', name, 'rabbitmq-diagnostics', '-q', 'check_running'],
                        timeout=min(8, remaining))
                break
            except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
                time.sleep(max(0, min(0.5, deadline - time.monotonic())))
        result = command(['java', '-Xmx64m', '-cp', 'classes:lib/*', 'ClientProbe',
                          str(args.port)], timeout=90, cwd=root)
        print(result.stdout, end='')
    except subprocess.CalledProcessError as error:
        print(error.stderr[-8000:])
        raise
    finally:
        owned = command(['docker', 'ps', '-aq', '--no-trunc', '--filter', f'name=^/{name}$',
                         '--filter', 'label=zooglass.task=rabbitmq-client-qualification']).stdout.strip()
        if owned:
            command(['docker', 'rm', '-fv', owned], timeout=20)


if __name__ == '__main__':
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
    main()

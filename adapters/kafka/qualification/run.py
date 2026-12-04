#!/usr/bin/env python3
"""Run only prepared client artifacts against a disposable loopback Kafka broker."""
import argparse
import hashlib
import json
from pathlib import Path
import signal
import subprocess
import sys
import time
import uuid

IMAGE = 'apache/kafka@sha256:1213eb3943d551e5ed1fca7a4e109001cee35770b66a02a0c37a8964efe09b69'


def command(args, timeout=15, cwd=None):
    return subprocess.run(args, check=True, capture_output=True, text=True, timeout=timeout, cwd=cwd)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('prepared', type=Path)
    parser.add_argument('--port', type=int, default=19092)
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
    if (root / 'broker-image.txt').read_text().strip() != IMAGE:
        raise ValueError('Prepared broker differs')
    command(['docker', 'image', 'inspect', IMAGE])  # Never pull during a test.
    name = 'zg-kafka-probe-' + uuid.uuid4().hex[:12]
    environment = {
        'KAFKA_OPTS': '-XX:-UseBASE64Intrinsics',
        'KAFKA_MAX_DECOMPRESSED_MESSAGE_BYTES': '65536',
        'KAFKA_NODE_ID': '1',
        'KAFKA_PROCESS_ROLES': 'broker,controller',
        'KAFKA_LISTENERS': 'EXTERNAL://:9092,CONTROLLER://:9093,INTERNAL://:9094',
        'KAFKA_ADVERTISED_LISTENERS': f'EXTERNAL://127.0.0.1:{args.port},INTERNAL://localhost:9094',
        'KAFKA_LISTENER_SECURITY_PROTOCOL_MAP': 'CONTROLLER:PLAINTEXT,EXTERNAL:PLAINTEXT,INTERNAL:PLAINTEXT',
        'KAFKA_INTER_BROKER_LISTENER_NAME': 'INTERNAL',
        'KAFKA_CONTROLLER_LISTENER_NAMES': 'CONTROLLER',
        'KAFKA_CONTROLLER_QUORUM_VOTERS': '1@localhost:9093',
        'KAFKA_OFFSETS_TOPIC_REPLICATION_FACTOR': '1',
        'KAFKA_TRANSACTION_STATE_LOG_REPLICATION_FACTOR': '1',
        'KAFKA_TRANSACTION_STATE_LOG_MIN_ISR': '1',
        'KAFKA_GROUP_INITIAL_REBALANCE_DELAY_MS': '0',
    }
    create = ['docker', 'create', '--pull=never', '--name', name, '--label', 'zooglass.task=kafka-client-qualification',
              '-p', f'127.0.0.1:{args.port}:9092']
    for key, value in environment.items():
        create += ['-e', f'{key}={value}']
    try:
        command(create + [IMAGE])
        command(['docker', 'start', name])
        deadline = time.monotonic() + 60
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise RuntimeError('Broker did not become ready within 60 seconds')
            try:
                command(['docker', 'exec', name, '/opt/kafka/bin/kafka-broker-api-versions.sh',
                         '--bootstrap-server', 'localhost:9094'], timeout=min(8, remaining))
                break
            except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
                time.sleep(max(0, min(0.5, deadline - time.monotonic())))
        result = command(['java', '-XX:-UseBASE64Intrinsics', '-cp', 'classes:lib/*', 'ClientProbe',
                          f'127.0.0.1:{args.port}'], timeout=90, cwd=root)
        print(result.stdout, end='')
    except subprocess.CalledProcessError as error:
        print(error.stderr[-8000:])
        raise
    finally:
        owned = command(['docker', 'ps', '-aq', '--no-trunc', '--filter', f'name=^/{name}$',
                         '--filter', 'label=zooglass.task=kafka-client-qualification']).stdout.strip()
        if owned:
            command(['docker', 'rm', '-fv', owned], timeout=20)


if __name__ == '__main__':
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
    main()

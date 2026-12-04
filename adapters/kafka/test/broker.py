#!/usr/bin/env python3
"""Owned, already-pulled Kafka fixture. Print readiness, then wait for stdin closure."""
import json
import signal
import subprocess
import sys
import time
import uuid

IMAGE = 'apache/kafka@sha256:1213eb3943d551e5ed1fca7a4e109001cee35770b66a02a0c37a8964efe09b69'

def command(args, timeout=15):
    return subprocess.run(args, check=True, capture_output=True, text=True, timeout=timeout)

def main():
    port = int(sys.argv[1])
    advertised_port = int(sys.argv[2]) if len(sys.argv) == 3 else port
    if not 1024 <= port <= 65535 or not 1024 <= advertised_port <= 65535:
        raise ValueError('Invalid loopback port')
    command(['docker', 'image', 'inspect', IMAGE])
    name = 'zg-kafka-input-' + uuid.uuid4().hex[:12]
    environment = {
        'KAFKA_OPTS': '-XX:-UseBASE64Intrinsics',
        'KAFKA_MAX_DECOMPRESSED_MESSAGE_BYTES': '65536',
        'KAFKA_NODE_ID': '1',
        'KAFKA_PROCESS_ROLES': 'broker,controller',
        'KAFKA_LISTENERS': 'EXTERNAL://:9092,CONTROLLER://:9093,INTERNAL://:9094',
        'KAFKA_ADVERTISED_LISTENERS': f'EXTERNAL://127.0.0.1:{advertised_port},INTERNAL://localhost:9094',
        'KAFKA_LISTENER_SECURITY_PROTOCOL_MAP': 'CONTROLLER:PLAINTEXT,EXTERNAL:PLAINTEXT,INTERNAL:PLAINTEXT',
        'KAFKA_INTER_BROKER_LISTENER_NAME': 'INTERNAL',
        'KAFKA_CONTROLLER_LISTENER_NAMES': 'CONTROLLER',
        'KAFKA_CONTROLLER_QUORUM_VOTERS': '1@localhost:9093',
        'KAFKA_OFFSETS_TOPIC_REPLICATION_FACTOR': '1',
        'KAFKA_TRANSACTION_STATE_LOG_REPLICATION_FACTOR': '1',
        'KAFKA_TRANSACTION_STATE_LOG_MIN_ISR': '1',
        'KAFKA_GROUP_INITIAL_REBALANCE_DELAY_MS': '0',
    }

    create = ['docker', 'create', '--pull=never', '--name', name,
              '--label', 'zooglass.task=kafka-input-test', '-p', f'127.0.0.1:{port}:9092']
    for key, value in environment.items():
        create += ['-e', f'{key}={value}']
    try:
        command(create + [IMAGE])
        command(['docker', 'start', name])
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            try:
                command(['docker', 'exec', name, '/opt/kafka/bin/kafka-broker-api-versions.sh',
                         '--bootstrap-server', 'localhost:9094'], min(8, max(1, deadline-time.monotonic())))
                break
            except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
                time.sleep(0.2)
        else:
            raise TimeoutError('Broker readiness deadline')
        print(json.dumps({'bootstrap': f'127.0.0.1:{port}'}), flush=True)
        sys.stdin.readline()
    finally:
        owned = command(['docker', 'ps', '-aq', '--no-trunc', '--filter', f'name=^/{name}$',
                         '--filter', 'label=zooglass.task=kafka-input-test']).stdout.strip()
        if owned:
            command(['docker', 'rm', '-fv', owned], 20)

if __name__ == '__main__':
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
    main()

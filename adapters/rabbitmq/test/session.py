#!/usr/bin/env python3
"""Qualify the prepared reader's broker lifecycle and finite memory behaviour."""
import argparse
import json
import os
import signal
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import subprocess
import sys
from threading import Event, Lock, Thread

from broker_fixture import BrokerFixture

ROOT = Path(__file__).resolve().parents[1]


class BlockedTarget:
    """Accept a WebSocket upgrade request and withhold the handshake until the owner's timeout."""

    def __enter__(self):
        self.requests = []
        self.lock = Lock()
        self.done = Event()
        target = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                with target.lock:
                    target.requests.append((self.path, self.headers.get('Upgrade', '').lower()))
                target.done.wait(25)

            def log_message(self, *unused):
                pass

        self.server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.thread = Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        return self

    def __exit__(self, *_):
        self.done.set()
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(5)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--only", choices=("timeout", "lifecycle", "heap"))
    group = parser.parse_args().only
    subprocess.run([sys.executable, ROOT / 'artifacts.py', '--check'], check=True, timeout=15)
    classpath = os.pathsep.join(str(ROOT / part) for part in
                               ('target/test-classes', 'target/classes', 'target/dependency/*'))
    # The publisher and independent observer negotiate wider frames to witness one above the
    # production reader's 8192-byte boundary using ordinary AMQP publishing and consuming.
    with BrokerFixture(frame_max=131072) as broker, BlockedTarget() as target:
        config = {
            'host': 'localhost', 'amqpPort': broker.amqp_port, 'managementPort': broker.management_port,
            'clusterName': 'rabbitmq-input-fixture', 'virtualHost': '/input', 'exchange': 'events',
            'queue': 'input', 'routingKeys': ['orders'],
            'queueLimits': {'messages': 100, 'bytes': 1048576, 'consumerTimeoutMs': 60000},
            'source': {'sourceId': 'orders', 'epoch': 'fixture', 'type': 'order',
                       'required': [{'viewId': 'orders', 'field': 'state'}]},
            'origin': f'http://127.0.0.1:{target.server.server_port}',
            'queueContinuity': 'fresh-broker', 'targetContinuity': 'unavailable-target-fixture',
            'limits': {'maxRecords': 100, 'maxBytes': 1048576, 'receiptBytes': 2048, 'maxStreams': 10},
            'security': {'profile': 'tls', 'principal': 'adapter', 'caSha256': broker.ca_sha256},
        }
        environment = dict(os.environ, ZOOGLASS_RABBITMQ_PASSWORD=broker.password,
                           ZOOGLASS_RABBITMQ_TEST_ADMIN_PASSWORD=broker.admin_password,
                           ZOOGLASS_RABBITMQ_CA_FILE=str(broker.root / 'ca.pem'),
                           ZOOGLASS_OPERATOR_TOKEN='blocked-endpoint-fixture-token-000000000001')
        path = broker.root / 'session.json'

        def verify(mode, timeout, *args):
            subprocess.run(['java', '-Djava.net.preferIPv4Stack=true', '--enable-native-access=ALL-UNNAMED',
                            '-Xmx64m', '-XX:+ExitOnOutOfMemoryError', '-cp', classpath,
                            'io.zooglass.rabbitmq.BrokerSessionTest', str(path), mode, *map(str, args)],
                           check=True, env=environment, timeout=timeout)

        path.write_text(json.dumps(config))
        if group in (None, 'timeout'):
            verify('fresh-timeout', 160)
        if group in (None, 'lifecycle'):
            verify('lifecycle', 30)
            verify('reused-timeout', 75)
        if group not in (None, 'heap'):
            return
        # This test-only queue must hold a confirmed backlog larger than the adapter's heap.
        config['queueLimits'].update(messages=3073, bytes=128 * 1024 * 1024)
        path.write_text(json.dumps(config))
        verify('backlog', 90)
        verify('heap', 55, broker.root / 'heap-journal')
        with target.lock:
            if target.requests != [('/events', 'websocket')] * 3:
                raise AssertionError(f'Expected three bounded upgrade attempts, observed {target.requests}')
        print('Three upgrade attempts at the unavailable target; no receipt was issued')


if __name__ == '__main__':
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
    main()

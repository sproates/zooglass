#!/usr/bin/env python3
"""Keep an owned broker alive for a parent test; stdout is a private fixture handshake."""
import json
import signal
import sys
from broker_fixture import BrokerFixture

signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
with BrokerFixture() as broker:
    print(json.dumps({'amqpPort': broker.amqp_port, 'managementPort': broker.management_port,
                      'caSha256': broker.ca_sha256, 'directory': str(broker.root),
                      'password': broker.password, 'adminPassword': broker.admin_password}), flush=True)
    # EOF transfers cleanup authority back to this context manager.
    sys.stdin.read()

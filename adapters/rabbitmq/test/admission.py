#!/usr/bin/env python3
"""Real broker admission qualification with prepared Java artifacts only."""
import copy
import hashlib
import json
import os
from pathlib import Path
import ssl
import sqlite3
import subprocess
import sys
import time
from broker_fixture import BrokerFixture, command

ROOT = Path(__file__).resolve().parents[1]


def main():
    subprocess.run([sys.executable, ROOT / 'artifacts.py', '--check'], check=True, timeout=15)
    classpath = os.pathsep.join(str(ROOT / part) for part in
                               ['target/test-classes', 'target/classes', 'target/dependency/*'])
    with BrokerFixture() as broker:
        config = {
            'host': 'localhost', 'amqpPort': broker.amqp_port, 'managementPort': broker.management_port,
            'clusterName': 'rabbitmq-input-fixture', 'virtualHost': '/input', 'exchange': 'events',
            'queue': 'input', 'routingKeys': ['orders'],
            'queueLimits': {'messages': 100, 'bytes': 1048576, 'consumerTimeoutMs': 60000},
            'source': {'sourceId': 'orders', 'epoch': 'first', 'type': 'order',
                       'required': [{'viewId': 'orders', 'field': 'state'}]},
            'origin': 'http://127.0.0.1:8080', 'queueContinuity': 'new-owned-fixture',
            'targetContinuity': 'new-owned-fixture',
            'limits': {'maxRecords': 100, 'maxBytes': 1048576, 'receiptBytes': 2048, 'maxStreams': 100},
            'security': {'profile': 'tls', 'principal': 'adapter', 'caSha256': broker.ca_sha256},
        }
        environment = dict(os.environ, ZOOGLASS_RABBITMQ_PASSWORD=broker.password,
                           ZOOGLASS_RABBITMQ_CA_FILE=str(broker.root / 'ca.pem'))
        def probe(mode, changed=None, env=None, expected=None):
            document = changed or config
            path = broker.root / 'adapter.json'
            path.write_text(json.dumps(document))
            result = subprocess.run(['java', '-Djava.net.preferIPv4Stack=true', '-Xmx64m', '-cp', classpath,
                                     'io.zooglass.rabbitmq.BrokerAdmissionTest', str(path), mode],
                                    env=env or environment, capture_output=True, text=True, timeout=20)
            if expected is None:
                if result.returncode:
                    raise AssertionError(result.stderr[-5000:])
            elif result.returncode == 0 or expected not in result.stderr:
                raise AssertionError('Expected refusal ' + expected + ': ' + result.stderr[-3000:] + '\nBroker diagnostics:\n' + command(['docker','logs','--tail','20',broker.name]))

        probe('http'); probe('amqp'); probe('acl')
        for mode in ['http', 'amqp']:
            bad = copy.deepcopy(config); bad['host'] = '127.0.0.1'
            probe(mode, bad, expected='SSLHandshakeException')
            bad = copy.deepcopy(config)
            wrong = broker.root / 'wrong-ca.pem'
            bad['security']['caSha256'] = hashlib.sha256(ssl.PEM_cert_to_DER_cert(wrong.read_text())).hexdigest()
            probe(mode, bad, dict(environment, ZOOGLASS_RABBITMQ_CA_FILE=str(wrong)), expected='SSLHandshakeException')
            probe(mode, env=dict(environment, ZOOGLASS_RABBITMQ_PASSWORD='wrong-password'),
                  expected='HTTP 401' if mode == 'http' else 'AuthenticationFailureException')
        bad = copy.deepcopy(config); bad['clusterName'] = 'different-broker'
        probe('http', bad, expected='cluster_name'); probe('amqp', bad, expected='identity')
        bad = copy.deepcopy(config); bad['routingKeys'] = ['not-bound']
        probe('http', bad, expected='Unexpected routing key')
        bad = copy.deepcopy(config); bad['queueLimits']['messages'] = 101
        probe('http', bad, expected='x-max-length')
        for endpoint in ['policies', 'operator-policies']:
            url = '/api/' + endpoint + '/%2Finput/unsafe'
            broker.request('PUT', url, {'pattern': '^input$', 'apply-to': 'quorum_queues',
                                       'definition': {'message-ttl': 60000}, 'priority': 0})
            field = 'policy' if endpoint == 'policies' else 'operator_policy'
            deadline = time.monotonic() + 5
            while broker.get('/api/queues/%2Finput/input?disable_stats=true')[field] != 'unsafe':
                if time.monotonic() > deadline:
                    raise AssertionError('Policy was not observed on the real queue')
                time.sleep(0.05)
            probe('http', expected='policy')
            broker.request('DELETE', url)
            deadline = time.monotonic() + 5
            while broker.get('/api/queues/%2Finput/input?disable_stats=true')[field] is not None:
                if time.monotonic() > deadline:
                    raise AssertionError('Policy removal was not observed')
                time.sleep(0.05)
        broker.request('PUT', '/api/permissions/%2Finput/adapter',
                       {'configure': '^$', 'write': '^$', 'read': '^$'})
        probe('amqp', expected='ACCESS_REFUSED')
        broker.request('PUT', '/api/permissions/%2Finput/adapter',
                       {'configure': '^$', 'write': '^$', 'read': '^input$'})
        broker.request('PUT', '/api/users/adapter', broker.user('adapter', broker.password, []))
        probe('http', expected='HTTP 401')
        broker.request('PUT', '/api/users/adapter', broker.user('adapter', broker.password, ['management']))
        probe('http'); probe('amqp')
        path = broker.root / 'adapter.json'
        path.write_text(json.dumps(config))
        journal = broker.root / 'journal'
        def operator(action, declarations=(), env=None):
            return subprocess.run(['java', '-Djava.net.preferIPv4Stack=true',
                                   '--enable-native-access=ALL-UNNAMED', '-Xmx64m', '-cp', classpath,
                                   'io.zooglass.rabbitmq.RabbitInput', action, str(path), str(journal), *declarations],
                                  env=environment if env is None else env,
                                  capture_output=True, text=True, timeout=20)
        refused = operator('init', ['wrong', 'new-owned-fixture'])
        assert refused.returncode != 0 and not journal.exists(), 'Refused init created journal'
        accepted = operator('init', ['new-owned-fixture', 'new-owned-fixture'])
        assert accepted.returncode == 0, accepted.stderr
        before = {p.name: p.read_bytes() for p in journal.iterdir() if p.is_file()}
        repeated = operator('init', ['new-owned-fixture', 'new-owned-fixture'])
        assert repeated.returncode != 0, 'Repeated init overwrote journal'
        after = {p.name: p.read_bytes() for p in journal.iterdir() if p.is_file()}
        assert before == after, 'Repeated init changed existing journal'
        offline = operator('status', env={k: v for k, v in os.environ.items() if not k.startswith('ZOOGLASS_')})
        assert offline.returncode == 0 and 'unresolved=none stop=none' in offline.stdout, offline.stderr
        # Observe an unsafe broker policy before subscription, then prove a later run cannot forget it.
        policy = '/api/policies/%2Finput/unsafe-startup'
        broker.request('PUT', policy, {'pattern': '^input$', 'apply-to': 'quorum_queues',
                                      'definition': {'message-ttl': 60000}, 'priority': 0})
        deadline = time.monotonic() + 5
        while broker.get('/api/queues/%2Finput/input?disable_stats=true')['policy'] != 'unsafe-startup':
            if time.monotonic() > deadline:
                raise AssertionError('Startup policy was not observed')
            time.sleep(0.05)
        run_environment = dict(environment, ZOOGLASS_OPERATOR_TOKEN='fixture-operator-token-at-least-32-characters')
        declarations = ['new-owned-fixture', 'new-owned-fixture']
        failed = operator('run', declarations + ['1'], run_environment)
        assert failed.returncode != 0, 'Run admitted unsafe broker policy'
        with sqlite3.connect(journal / 'journal.sqlite') as database:
            assert database.execute('SELECT stop_reason FROM identity').fetchone()[0] == 'broker-admission-refused'
        broker.request('DELETE', policy)
        deadline = time.monotonic() + 5
        while broker.get('/api/queues/%2Finput/input?disable_stats=true')['policy'] is not None:
            if time.monotonic() > deadline:
                raise AssertionError('Startup policy removal was not observed')
            time.sleep(0.05)
        assert operator('run', declarations + ['1'], run_environment).returncode != 0, 'Run forgot the durable stop'
        assert operator('resume', declarations).returncode == 0, 'Explicit reconciled resume failed'
        assert operator('resume', declarations).returncode != 0, 'Resume accepted a journal with no stop'
        assert 'unresolved=none stop=none' in operator('status', env={k: v for k, v in os.environ.items() if not k.startswith('ZOOGLASS_')}).stdout
        print('Pinned RabbitMQ TLS, hostname, trust, credentials, ACL and topology admission passed')


if __name__ == '__main__':
    main()

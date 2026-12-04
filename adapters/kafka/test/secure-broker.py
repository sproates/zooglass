#!/usr/bin/env python3
"""Disposable SCRAM/TLS broker. Only its authenticated listener is published on loopback."""
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import time
import uuid

IMAGE = 'apache/kafka@sha256:1213eb3943d551e5ed1fca7a4e109001cee35770b66a02a0c37a8964efe09b69'
TOPIC = 'secure-input'
GROUP = 'secure-input-reader'
PRINCIPAL = 'adapter'


def run(args, *, timeout=20, data=None):
    return subprocess.run(args, input=data, stdin=subprocess.DEVNULL if data is None else None,
                          check=True, capture_output=True, text=True, timeout=timeout).stdout


def certificates(directory):
    def openssl(*args):
        return run(['openssl', *map(str, args)])

    ca_config = directory / 'ca.cnf'
    ca_config.write_text('[req]\ndistinguished_name=dn\nx509_extensions=ca\n[dn]\n[ca]\n'
                         'basicConstraints=critical,CA:TRUE\nkeyUsage=critical,keyCertSign,cRLSign\n')
    for name in ['ca', 'wrong-ca']:
        openssl('req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-sha256', '-days', '2',
                '-subj', '/CN=fixture-' + name, '-config', ca_config,
                '-keyout', directory / (name + '.key'), '-out', directory / (name + '.pem'))
    openssl('req', '-new', '-newkey', 'rsa:2048', '-nodes', '-subj', '/CN=localhost',
            '-keyout', directory / 'leaf.key', '-out', directory / 'leaf.csr')
    extensions = directory / 'server.ext'
    extensions.write_text('subjectAltName=DNS:localhost\nbasicConstraints=CA:FALSE\n'
                          'keyUsage=digitalSignature,keyEncipherment\nextendedKeyUsage=serverAuth\n')
    openssl('x509', '-req', '-in', directory / 'leaf.csr', '-CA', directory / 'ca.pem',
            '-CAkey', directory / 'ca.key', '-set_serial', '12345', '-days', '2', '-sha256',
            '-extfile', extensions, '-out', directory / 'leaf.crt')
    expired_config = directory / 'expired.cnf'
    expired_config.write_text('[ca]\ndefault_ca=test\n[test]\n'
                              f'new_certs_dir={directory}\ndatabase={directory}/ca-index\nserial={directory}/ca-serial\n'
                              'default_md=sha256\npolicy=subject\n[subject]\ncommonName=supplied\n'
                              '[extensions]\nbasicConstraints=critical,CA:TRUE\n')
    (directory / 'ca-index').touch()
    (directory / 'ca-serial').write_text('ABCD\n')
    openssl('ca', '-batch', '-notext', '-config', expired_config, '-extensions', 'extensions',
            '-in', directory / 'leaf.csr', '-cert', directory / 'ca.pem', '-keyfile', directory / 'ca.key',
            '-startdate', '000101000000Z', '-enddate', '000102000000Z', '-out', directory / 'expired-ca.pem')
    key = openssl('pkcs8', '-topk8', '-nocrypt', '-in', directory / 'leaf.key')
    server = directory / 'server.pem'
    server.write_text(key + (directory / 'leaf.crt').read_text() + (directory / 'ca.pem').read_text())
    # Docker copies this one file as root. The broker image runs as an unprivileged user.
    # Its source directory is private (0700), and only this owned container receives the key.
    server.chmod(0o644)


def main(port, directory):
    directory.mkdir(mode=0o700)
    certificates(directory)
    run(['docker', 'image', 'inspect', IMAGE])
    name = 'zg-kafka-secure-' + uuid.uuid4().hex[:12]
    label = 'zooglass.task=kafka-secure-input-test'
    settings = {
        'KAFKA_MAX_DECOMPRESSED_MESSAGE_BYTES': '65536',
        'KAFKA_NODE_ID': '1', 'KAFKA_PROCESS_ROLES': 'broker,controller',
        'KAFKA_LISTENERS': 'EXTERNAL://:9092,CONTROLLER://127.0.0.1:9093,INTERNAL://127.0.0.1:9094',
        'KAFKA_ADVERTISED_LISTENERS': f'EXTERNAL://localhost:{port},INTERNAL://localhost:9094',
        'KAFKA_LISTENER_SECURITY_PROTOCOL_MAP': 'CONTROLLER:PLAINTEXT,EXTERNAL:SASL_SSL,INTERNAL:PLAINTEXT',
        'KAFKA_INTER_BROKER_LISTENER_NAME': 'INTERNAL', 'KAFKA_CONTROLLER_LISTENER_NAMES': 'CONTROLLER',
        'KAFKA_CONTROLLER_QUORUM_VOTERS': '1@127.0.0.1:9093', 'KAFKA_OFFSETS_TOPIC_REPLICATION_FACTOR': '1',
        'KAFKA_SASL_ENABLED_MECHANISMS': 'SCRAM-SHA-256', 'KAFKA_SSL_KEYSTORE_TYPE': 'PEM',
        'KAFKA_SSL_KEYSTORE_LOCATION': '/tmp/fixture-server.pem',
        'KAFKA_OPTS': '-XX:-UseBASE64Intrinsics -Djava.security.auth.login.config=/tmp/fixture-jaas.conf',
        'KAFKA_AUTHORIZER_CLASS_NAME': 'org.apache.kafka.metadata.authorizer.StandardAuthorizer',
        'KAFKA_SUPER_USERS': 'User:ANONYMOUS', 'KAFKA_ALLOW_EVERYONE_IF_NO_ACL_FOUND': 'false',
    }
    create = ['docker', 'create', '--pull=never', '--name', name, '--label', label, '-p', f'127.0.0.1:{port}:9092']
    for key, value in settings.items():
        create.extend(['-e', f'{key}={value}'])

    def cli(tool, *args, data=None, timeout=20):
        return run(['docker', 'exec', '-i', name, '/opt/kafka/bin/kafka-' + tool + '.sh',
                    '--bootstrap-server', '127.0.0.1:9094', *args], data=data, timeout=timeout)

    def acl(add, resource, *operations):
        change = ['--add'] if add else ['--remove', '--force']
        flags = [flag for operation in operations for flag in ['--operation', operation]]
        cli('acls', *change, '--allow-principal', 'User:' + PRINCIPAL, *resource, *flags)

    jaas = directory / 'jaas.conf'
    jaas.write_text('KafkaServer { org.apache.kafka.common.security.scram.ScramLoginModule required; };\n')
    jaas.chmod(0o644)
    try:
        run(create + [IMAGE])
        run(['docker', 'cp', str(directory / 'server.pem'), name + ':/tmp/fixture-server.pem'])
        run(['docker', 'cp', str(jaas), name + ':/tmp/fixture-jaas.conf'])
        run(['docker', 'start', name])
        deadline = time.monotonic() + 55
        while True:
            try:
                cli('broker-api-versions', timeout=min(8, max(1, deadline - time.monotonic())))
                break
            except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
                if time.monotonic() >= deadline:
                    raise TimeoutError('Secure broker readiness deadline')
        # The SCRAM password is transported by stdin, never embedded in command arguments or Docker env.
        password = os.environ['ZOOGLASS_KAFKA_PASSWORD']
        if not re.fullmatch('[a-f0-9]{48}', password):
            raise ValueError('Expected a generated fixture credential')
        # This private client command reads its one-time properties through a pipe inside the container.
        cli('configs', '--alter', '--entity-type', 'users', '--entity-name', PRINCIPAL,
            '--add-config-file', '/dev/stdin', data=f'SCRAM-SHA-256=iterations=8192,password={password}\n')
        cli('topics', '--create', '--topic', TOPIC, '--partitions', '1', '--replication-factor', '1',
            '--config', 'cleanup.policy=delete', '--config', 'compression.type=uncompressed',
            '--config', 'max.message.bytes=65536', '--config', 'max.decompressed.message.bytes=65536')
        topic_id = re.search(r'TopicId:\s*(\S+)', cli('topics', '--describe', '--topic', TOPIC)).group(1)
        cluster_text = run(['docker', 'exec', name, '/opt/kafka/bin/kafka-cluster.sh', 'cluster-id',
                            '--bootstrap-server', '127.0.0.1:9094'])
        cluster_id = re.search(r'Cluster ID:\s*(\S+)', cluster_text).group(1)
        acl(True, ['--cluster'], 'Describe')
        acl(True, ['--topic', TOPIC], 'Read', 'DescribeConfigs')
        acl(True, ['--group', GROUP], 'Read', 'Describe')
        print(json.dumps(dict(bootstrap=f'localhost:{port}', topic=TOPIC, group=GROUP, clusterId=cluster_id,
                              topicId=topic_id, caFile=str(directory / 'ca.pem'), wrongCaFile=str(directory / 'wrong-ca.pem'))),
              flush=True)
        appended = 0
        for line in sys.stdin:
            command = line.strip()
            result = {}
            if command.startswith('{'):
                # Sent over this private control pipe. Check all broker logs without printing their content.
                secrets = json.loads(command)['checkLogSecrets']
                if len(secrets) != 3 or not all(isinstance(s, str) and len(s) >= 24 for s in secrets):
                    raise ValueError('Invalid fixture log check')
                logs = subprocess.run(['docker', 'logs', name], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                      check=True, timeout=10).stdout
                if any(s.encode() in logs for s in secrets):
                    raise AssertionError('Credential found in broker logs')
            elif command in ('deny-config', 'grant-config'):
                acl(command == 'grant-config', ['--topic', TOPIC], 'DescribeConfigs')
            elif command in ('deny-commit', 'grant-commit'):
                acl(command == 'grant-commit', ['--group', GROUP], 'Read')
            elif command == 'append':
                appended += 1
                cli('console-producer', '--topic', TOPIC, '--property', 'parse.key=true', '--property', 'key.separator=:',
                    data=f'item:{{"amount":{appended}}}\n')
            elif command == 'checkpoint':
                try:
                    output = cli('consumer-groups', '--describe', '--group', GROUP)
                except subprocess.CalledProcessError as error:
                    if 'does not exist' not in error.stdout + error.stderr:
                        raise
                    output = ''
                offset = re.search(r'^' + GROUP + r'\s+' + TOPIC + r'\s+0\s+(\d+)\s', output, re.MULTILINE)
                result['offset'] = int(offset.group(1)) if offset else None
            else:
                raise ValueError('Unknown fixture instruction')
            print(json.dumps(result), flush=True)
    finally:
        owned = run(['docker', 'ps', '-aq', '--no-trunc', '--filter', f'name=^/{name}$', '--filter', 'label=' + label]).strip()
        if owned:
            run(['docker', 'rm', '-fv', owned])


if __name__ == '__main__':
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
    port = int(sys.argv[1])
    if not 1024 <= port <= 65535:
        raise ValueError('Invalid broker port')
    main(port, Path(sys.argv[2]).resolve())

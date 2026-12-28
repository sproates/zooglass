"""Owned, pinned RabbitMQ TLS fixture. No image pulls or application builds."""
import base64
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import re
import secrets
import shutil
import signal
import ssl
import subprocess
import tempfile
import time
import urllib.request
import uuid

IMAGE = 'rabbitmq@sha256:d74949457982b2e9d353f8c983f6b490b3b19b83c75209761c338df4c886fc52'
LABEL = 'zooglass.task=rabbitmq-consumer-test'


def command(args, timeout=20):
    return subprocess.run(list(map(str, args)), check=True, capture_output=True,
                          text=True, timeout=timeout).stdout.strip()


def password_hash(password):
    salt = secrets.token_bytes(4)
    return base64.b64encode(salt + hashlib.sha256(salt + password.encode()).digest()).decode()


@dataclass(frozen=True)
class QueueProfile:
    vhost: str
    queue: str
    key: str
    principal: str
    messages: int
    size_bytes: int


DEFAULT_QUEUE = QueueProfile('/input', 'input', 'orders', 'adapter', 100, 1048576)
# Independently provision the topology the mixed-source operator guide calls for.
MIXED_ORDERS_QUEUE = QueueProfile('/zooglass', 'zooglass-payments', 'payments',
                                'zooglass-reader', 10000, 33554432)


class BrokerFixture:
    def __init__(self, frame_max=8192, queue_profile=DEFAULT_QUEUE):
        if frame_max not in (8192, 131072):
            raise ValueError("Unsupported fixture frame bound")
        self.frame_max = frame_max
        self.profile = queue_profile
        self.owner = uuid.uuid4().hex
        self.name = 'zg-rabbit-input-' + self.owner[:12]
        self.temporary = tempfile.TemporaryDirectory(prefix='zg-rabbit-input-')
        self.root = Path(self.temporary.name)
        self.password = secrets.token_hex(24)
        self.admin_password = secrets.token_hex(24)
        self.create_attempted = False

    def __enter__(self):
        try:
            self.start()
            return self
        except BaseException:
            self.__exit__(None, None, None)
            raise

    def start(self):
        command(['docker', 'image', 'inspect', IMAGE])
        self.certificates()
        profile = self.profile
        definitions = {
            'users': [self.user(profile.principal, self.password, ['management']),
                      self.user('fixture-admin', self.admin_password, ['administrator'])],
            'vhosts': [{'name': profile.vhost}],
            'permissions': [
                {'user': profile.principal, 'vhost': profile.vhost, 'configure': '^$', 'write': '^$', 'read': '^' + re.escape(profile.queue) + '$'},
                {'user': 'fixture-admin', 'vhost': profile.vhost, 'configure': '.*', 'write': '.*', 'read': '.*'}],
            'queues': [{'name': profile.queue, 'vhost': profile.vhost, 'durable': True, 'auto_delete': False,
                        'arguments': {'x-queue-type': 'quorum', 'x-delivery-limit': -1,
                                      'x-overflow': 'reject-publish', 'x-max-length': profile.messages,
                                      'x-max-length-bytes': profile.size_bytes, 'x-consumer-timeout': 60000}}],
            'exchanges': [{'name': 'events', 'vhost': profile.vhost, 'type': 'direct', 'durable': True,
                           'auto_delete': False, 'internal': False, 'arguments': {}}],
            'bindings': [{'source': 'events', 'vhost': profile.vhost, 'destination': profile.queue,
                          'destination_type': 'queue', 'routing_key': profile.key, 'arguments': {}}],
        }
        (self.root / 'definitions.json').write_text(json.dumps(definitions))
        (self.root / 'enabled_plugins').write_text('[rabbitmq_management].\n')
        (self.root / 'rabbitmq.conf').write_text(f'''listeners.tcp = none
listeners.ssl.default = 5671
ssl_options.cacertfile = /tmp/fixture/ca.pem
ssl_options.certfile = /tmp/fixture/server.pem
ssl_options.keyfile = /tmp/fixture/server.key
ssl_options.verify = verify_none
ssl_options.fail_if_no_peer_cert = false
management.ssl.port = 15671
management.ssl.cacertfile = /tmp/fixture/ca.pem
management.ssl.certfile = /tmp/fixture/server.pem
management.ssl.keyfile = /tmp/fixture/server.key
cluster_name = rabbitmq-input-fixture
frame_max = {self.frame_max}
max_message_size = 131072
definitions.import_backend = local_filesystem
definitions.local.path = /tmp/fixture/definitions.json
''')
        # The source directory is private. Only this owned container receives its contents.
        broker_files = self.root / 'broker-files'
        broker_files.mkdir(mode=0o755)
        broker_files.chmod(0o755)  # The outer 0700 directory keeps host files private under any umask.
        for name in ['rabbitmq.conf', 'definitions.json', 'enabled_plugins', 'ca.pem', 'server.pem', 'server.key']:
            copied = broker_files / name
            shutil.copyfile(self.root / name, copied)
            copied.chmod(0o644)
        # If the serving parent times out during create, obtain the daemon's result before
        # delivering SIGTERM. An ambiguous Docker failure still goes through ownership lookup.
        previous = signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGTERM})
        try:
            # Cold container creation can exceed the general 20s command limit.
            # Leave 35s of the parent 75s handshake for configuration and readiness.
            self.create_attempted = True
            command(['docker', 'create', '--pull=never', '--name', self.name, '--label', LABEL,
                     '--label', 'zooglass.fixture=' + self.owner,
                     '-p', '127.0.0.1::5671', '-p', '127.0.0.1::15671',
                     '-e', 'RABBITMQ_SERVER_ADDITIONAL_ERL_ARGS=+S 2:2',
                     '-e', 'RABBITMQ_CONFIG_FILE=/tmp/fixture/rabbitmq.conf',
                     '-e', 'RABBITMQ_ENABLED_PLUGINS_FILE=/tmp/fixture/enabled_plugins', IMAGE], timeout=40)
        finally:
            signal.pthread_sigmask(signal.SIG_SETMASK, previous)
        command(['docker', 'cp', str(broker_files), self.name + ':/tmp/fixture'])
        command(['docker', 'start', self.name])
        self.amqp_port = int(command(['docker', 'port', self.name, '5671/tcp']).rsplit(':', 1)[1])
        self.management_port = int(command(['docker', 'port', self.name, '15671/tcp']).rsplit(':', 1)[1])
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            if command(['docker', 'inspect', '--format', '{{.State.Running}}', self.name]) != 'true':
                raise RuntimeError('Fixture exited: ' + command(['docker', 'logs', '--tail', '120', self.name])[:6000])
            try:
                self.get('/api/overview', admin=True)
                return
            except (OSError, TimeoutError) as failure:
                last_failure = failure
                time.sleep(0.3)
        raise TimeoutError("RabbitMQ TLS fixture did not become ready") from last_failure

    @staticmethod
    def user(name, password, tags):
        return {'name': name, 'password_hash': password_hash(password),
                'hashing_algorithm': 'rabbit_password_hashing_sha256', 'tags': tags}

    def certificates(self):
        def openssl(*args):
            return command(['openssl', *args])
        config = self.root / 'ca.cnf'
        config.write_text('[req]\ndistinguished_name=dn\nx509_extensions=ca\n[dn]\n[ca]\n'
                          'basicConstraints=critical,CA:TRUE\nkeyUsage=critical,keyCertSign,cRLSign\nsubjectKeyIdentifier=hash\nauthorityKeyIdentifier=keyid:always\n')
        for name in ['ca', 'wrong-ca']:
            openssl('req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-sha256', '-days', '2',
                    '-subj', '/CN=' + name, '-config', config,
                    '-keyout', self.root / (name + '.key'), '-out', self.root / (name + '.pem'))
        openssl('req', '-new', '-newkey', 'rsa:2048', '-nodes', '-subj', '/CN=localhost',
                '-keyout', self.root / 'server.key', '-out', self.root / 'server.csr')
        extensions = self.root / 'server.ext'
        extensions.write_text('subjectAltName=DNS:localhost\nbasicConstraints=CA:FALSE\n'
                              'keyUsage=digitalSignature,keyEncipherment\nextendedKeyUsage=serverAuth\nsubjectKeyIdentifier=hash\nauthorityKeyIdentifier=keyid:always\n')
        openssl('x509', '-req', '-in', self.root / 'server.csr', '-CA', self.root / 'ca.pem',
                '-CAkey', self.root / 'ca.key', '-set_serial', '3', '-days', '2', '-sha256',
                '-extfile', extensions, '-out', self.root / 'server.pem')
        der = ssl.PEM_cert_to_DER_cert((self.root / 'ca.pem').read_text())
        self.ca_sha256 = hashlib.sha256(der).hexdigest()

    def get(self, path, admin=False):
        return self.request('GET', path, admin=admin)

    def request(self, method, path, body=None, admin=True):
        user, password = ('fixture-admin', self.admin_password) if admin else (self.profile.principal, self.password)
        request = urllib.request.Request(f'https://localhost:{self.management_port}' + path,
                                         data=None if body is None else json.dumps(body).encode(), method=method)
        request.add_header('Content-Type', 'application/json')
        request.add_header('Authorization', 'Basic ' + base64.b64encode(f'{user}:{password}'.encode()).decode())
        context = ssl.create_default_context(cafile=str(self.root / 'ca.pem'))
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), urllib.request.HTTPSHandler(context=context))
        with opener.open(request, timeout=3) as response:
            data = response.read(65537)
            if len(data) > 65536:
                raise ValueError("Fixture HTTP response exceeds budget")
            return json.loads(data) if data else None

    def __exit__(self, *_):
        try:
            if self.create_attempted:
                # A successful empty listing means create left no container. A failed inspection
                # propagates, since it cannot establish that cleanup succeeded.
                actual = command(['docker', 'container', 'ls', '--all', '--no-trunc',
                                  '--filter', 'name=^/' + self.name + '$',
                                  '--format', '{{.ID}} {{.Label "zooglass.task"}} {{.Label "zooglass.fixture"}}'])
                if not actual:
                    return
                container, *labels = actual.split()
                if labels != ['rabbitmq-consumer-test', self.owner]:
                    raise RuntimeError('Fixture ownership differs; refusing cleanup')
                command(['docker', 'rm', '-fv', container])
        finally:
            self.temporary.cleanup()

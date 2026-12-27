"""Fixed-origin public npm reads and single-attempt writes for the browser package."""
from base64 import b64encode
from hashlib import sha256, sha512
import json
from http.client import HTTPSConnection
from io import BytesIO
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile

from admission import decode, require
from browser_candidate import NAME
from coordinates import validate_version
from npm_owner import REGISTRY, cli_environment

TAG = 'candidate'
# npm retained this exact metadata record alongside the first public package.
STUB = '0.0.0-stage'
STUB_SHA256 = '10fe0b0efb37f8deec4c67b4a7867b936d044618310a56d50f176dc4feeb6839'


def integrity(raw):
    return 'sha512-' + b64encode(sha512(raw).digest()).decode('ascii')


def validate_archive(raw, version):
    # npm takes the destination, version and some configuration from the tarball.
    validate_version(version, release=True)
    with tarfile.open(fileobj=BytesIO(raw), mode='r:gz') as archive:
        names = set()
        for entry in archive:
            parts = entry.name.split('/')
            require(entry.isfile() and parts[0] == 'package' and len(parts) > 1
                    and not {'', '.', '..'}.intersection(parts) and '\\' not in entry.name
                    and entry.name not in names, 'Unexpected npm archive entry')
            names.add(entry.name)
        require('package/package.json' in names, 'Missing npm package metadata')
        require(archive.getmember('package/package.json').size <= 65536, 'Oversized npm metadata')
        metadata = decode(archive.extractfile('package/package.json').read())
    require(isinstance(metadata, dict) and metadata.get('name') == NAME
            and metadata.get('version') == version and metadata.get('publishConfig') == {'access': 'public'}
            and not {'tag', 'scripts', 'private'}.intersection(metadata), 'Unexpected npm package metadata')


def _get(path, limit, *, allow_missing=False):
    # No credentials, redirects or URLs supplied by the registry.
    connection = HTTPSConnection('registry.npmjs.org', timeout=30)
    try:
        connection.request('GET', path, headers={'Cache-Control': 'no-cache', 'Accept': 'application/json'
                                                if allow_missing else 'application/octet-stream'})
        response = connection.getresponse()
        if allow_missing and response.status == 404:
            require(decode(response.read(1024)) == {'error': 'Not found'}, 'Unexpected npm absence response')
            return None
        require(response.status == 200, 'Unexpected npm registry response')
        data = response.read(limit + 1)
        require(len(data) <= limit and response.length in (None, 0), 'Invalid npm response length')
        return data
    finally:
        connection.close()


def observe(version, raw=None):
    """Return the complete tag map and whether the exact public bytes exist."""
    validate_version(version, release=True)
    metadata = _get('/@zooglass%2fbrowser', 16 * 1024 * 1024, allow_missing=True)
    if metadata is None:
        return {}, False
    package = decode(metadata)
    require(isinstance(package, dict) and package.get('name') == NAME, 'Unexpected npm package')
    tags, versions = package.get('dist-tags'), package.get('versions')
    require(isinstance(tags, dict) and isinstance(versions, dict) and versions
            and all(isinstance(v, str) and v in versions for v in tags.values()), 'Invalid npm metadata')
    target = tuple(map(int, version.split('.')))
    if STUB in versions:
        stub = json.dumps(versions[STUB], sort_keys=True).encode()
        require(sha256(stub).hexdigest() == STUB_SHA256 and STUB not in tags.values()
                and '0.1.5' in versions, 'Unexpected npm staging placeholder')
    for existing in versions.keys() - {STUB}:
        validate_version(existing, release=True)
        require(tuple(map(int, existing.split('.'))) <= target, 'Newer npm release exists')
    if version not in versions:
        return tags, False
    require(raw is not None, 'Browser version already published')
    record = versions[version]
    path = f'/{NAME}/-/browser-{version}.tgz'
    require(isinstance(record, dict) and record.get('name') == NAME and record.get('version') == version
            and isinstance(record.get('dist'), dict) and record['dist'].get('integrity') == integrity(raw)
            and record['dist'].get('tarball') == REGISTRY + path[1:], 'Unexpected npm version or integrity')
    require(_get(path, len(raw)) == raw, 'Downloaded npm archive differs')
    return tags, True


def require_terminal():
    require(sys.stdin.isatty() and sys.stdout.isatty() and sys.stderr.isatty(),
            'Run npm publication in an interactive terminal for two-factor authentication')


class UnconfirmedWrite(ValueError):
    """The CLI exited unsuccessfully. This does not establish registry absence."""


def _write(arguments, raw=None):
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        # A scoped user registry takes precedence over --registry alone.
        (root / 'package.json').write_text('{"private":true}')
        (root / '.npmrc').write_text(f'@zooglass:registry={REGISTRY}\n')
        if raw is not None:
            (root / 'browser.tgz').write_bytes(raw)
        try:
            subprocess.run(['npm', *arguments, f'--registry={REGISTRY}', '--ignore-scripts',
                            '--fetch-retries=0', '--no-progress', '--loglevel=notice', '--logs-max=0', '--no-force'],
                           env=cli_environment(), cwd=root, check=True, timeout=300, stdout=sys.stderr)
        except (OSError, subprocess.SubprocessError):
            raise UnconfirmedWrite('npm write unconfirmed. Inspect the registry before proceeding.') from None


def publish(version, raw):
    validate_archive(raw, version)
    _write(['publish', './browser.tgz', '--access=public', f'--tag={TAG}', '--provenance=false'], raw)


def promote(version):
    validate_version(version, release=True)
    _write(['dist-tag', 'add', f'{NAME}@{version}', 'latest'])

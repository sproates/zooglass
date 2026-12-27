"""Read-only check of the operator's existing npm login, separate from offline admission."""
import argparse
from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile


REGISTRY = 'https://registry.npmjs.org/'


def cli_environment():
    # Use the operator's normal home login for both identity checks and writes.
    return {key: os.environ[key] for key in ('HOME', 'PATH', 'LANG') if key in os.environ}


@contextmanager
def registry_directory():
    # A home @zooglass:registry overrides --registry for scoped CLI operations.
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        (root / 'package.json').write_text('{"private":true}')
        (root / '.npmrc').write_text(f'@zooglass:registry={REGISTRY}\n')
        yield root


def query(directory, *arguments):
    # Avoid project npm configuration. Never echo raw profile or registry errors.
    try:
        result = subprocess.run(
            ['npm', *arguments, f'--registry={REGISTRY}', '--loglevel=silent',
             '--fetch-retries=0', '--prefer-online', '--offline=false'],
            cwd=directory, env=cli_environment(), capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        raise ValueError('Unable to contact npm with the installed CLI') from None
    if result.returncode:
        raise ValueError('npm lookup failed. Check the login and registry connection.')
    return result.stdout.strip()


def check_owner(account):
    if not re.fullmatch(r'[a-z0-9][a-z0-9._-]*', account):
        raise ValueError('Expected an npm username')
    with registry_directory() as directory:
        if query(directory, 'profile', 'get', 'name', '--json=false') != account:
            raise ValueError('The signed-in npm account differs from the expected publisher')
        raw = query(directory, 'org', 'ls', 'zooglass', account, '--json')
        try:
            roster = json.loads(raw)
        except json.JSONDecodeError:
            raise ValueError('Unexpected npm organisation response') from None
        if roster != {account: 'owner'}:
            raise ValueError('Expected a ZooGlass npm organisation owner')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--account', required=True)
    args = parser.parse_args()
    try:
        check_owner(args.account)
    except ValueError as error:
        parser.exit(1, f'{error}\n')
    print(f'{args.account} is an owner of @zooglass on npm.')

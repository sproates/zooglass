#!/usr/bin/env python3
"""Explicitly prepare disposable TEST signatures, never a publisher identity or release."""
import argparse
from pathlib import Path
import subprocess
import tempfile

from compatibility_manifest import write_json
from release import payload_names
from release_bundle import gpg


def prepare(output):
    output = Path(output).resolve()
    if output.exists():
        raise ValueError('Signing fixture output must not exist')
    output.mkdir(parents=True)
    # The throwaway private key lives only in this temporary directory, never in evidence.
    with tempfile.TemporaryDirectory(prefix='zg-test-key-', dir='/tmp') as temporary:
        home = Path(temporary)
        home.chmod(0o700)
        try:
            subprocess.run(['gpg', '--homedir', str(home), '--batch', '--pinentry-mode', 'loopback',
                            '--passphrase', '', '--quick-generate-key', 'ZooGlass TEST ONLY <test@example.invalid>',
                            'ed25519', 'sign', '1d'], check=True, timeout=60)
            listing = gpg(home, '--with-colons', '--list-keys').decode()
            primary = next(line.split(':')[9] for line in listing.splitlines() if line.startswith('fpr:'))
            (output / 'public-key.asc').write_bytes(gpg(home, '--armor', '--export', primary))
            for name in sorted(payload_names('0.1.0')):
                source = output / name
                source.write_bytes(('Disposable signature fixture: ' + name + '\n').encode())
                gpg(home, '--pinentry-mode', 'loopback', '--passphrase', '', '--armor', '--local-user', primary,
                    '--output', output / (name + '.asc'), '--detach-sign', source)
            write_json(output / 'fixture.json', {'format': 1, 'purpose': 'test-only', 'primaryFingerprint': primary})
        finally:
            subprocess.run(['gpgconf', '--homedir', str(home), '--kill', 'gpg-agent'], check=False, timeout=15)
    return primary


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    print(prepare(parser.parse_args().output))

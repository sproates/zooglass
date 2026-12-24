#!/usr/bin/env python3
"""Sign prepared Java artifacts and optionally compile browser downloads. Never publish."""
import argparse
import os
from pathlib import Path
import subprocess
import tempfile

from signed_package import freeze_package, verify_package
from compatibility_manifest import digest, write_json
from prepare_publication_rehearsal import validate_destination
from release_bundle import freeze_bundle, gpg


def prepare(candidate, prepared, prepared_sha256, qualification, qualification_sha256, release_notes, output, browser=False):
    if any(os.environ.get(key) for key in (
            'ZOOGLASS_CENTRAL_TOKEN', 'ZOOGLASS_GITHUB_TOKEN', 'NPM_TOKEN', 'NODE_AUTH_TOKEN')):
        raise ValueError('Unset publisher credentials before local rehearsal')
    candidate, prepared, qualification, release_notes, output = (
        Path(p).resolve() for p in (candidate, prepared, qualification, release_notes, output))
    validate_destination(output, [candidate, prepared, qualification, release_notes])
    output.mkdir(parents=True)
    with tempfile.TemporaryDirectory(prefix='zg-combined-rehearsal-', dir='/tmp') as temporary:
        root = Path(temporary)
        home = root / 'key'
        home.mkdir(mode=0o700)
        try:
            subprocess.run(['gpg', '--homedir', str(home), '--batch', '--pinentry-mode', 'loopback',
                            '--passphrase', '', '--quick-generate-key',
                            'ZooGlass REHEARSAL ONLY <test@example.invalid>', 'ed25519', 'sign', '1d'],
                           check=True, timeout=60)
            primary = next(line.split(':')[9] for line in gpg(home, '--with-colons', '--list-keys').decode().splitlines()
                           if line.startswith('fpr:'))
            # Existing Maven signing and compatibility logic remains the sole implementation.
            import json
            baseline_sha = json.loads((qualification / 'report.json').read_text())['inputs']['baselineManifestSha256']
            embedded = root / 'embedded'
            freeze_bundle(candidate / 'first', candidate / 'second', prepared, baseline_sha, prepared_sha256,
                          release_notes, embedded, home, primary)
            package = output / 'package'
            signed = freeze_package(
                candidate, prepared, prepared_sha256, qualification, qualification_sha256,
                embedded, digest(embedded / 'manifest.json'), package, home, primary)
            if browser:
                from browser_candidate import freeze
                browser_pin = freeze(package, signed, home, primary, output / 'browser')
        finally:
            subprocess.run(['gpgconf', '--homedir', str(home), '--kill', 'gpg-agent'], check=False, timeout=15)
    pin = digest(package / 'manifest.json')
    verify_package(package, pin, package / 'embedded/evidence/public-key.asc', primary)
    reference = {'format': 1, 'purpose': 'local-rehearsal-only',
                 'packageManifestSha256': pin, 'primaryFingerprint': primary}
    if browser:
        reference['browserManifestSha256'] = browser_pin
    write_json(output / 'reference.json', reference)
    return reference


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('candidate', 'prepared', 'qualification', 'release-notes', 'output'):
        parser.add_argument('--' + name, type=Path, required=True)
    for name in ('prepared-sha256', 'qualification-sha256'):
        parser.add_argument('--' + name, required=True)
    parser.add_argument('--browser', action='store_true', help='Build browser archives twice and sign their rehearsal inventory')
    result = prepare(**vars(parser.parse_args()))
    print('Prepared disposable signed package; no release publication')
    print('Package manifest SHA-256: ' + result['packageManifestSha256'])

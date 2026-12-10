"""Detached signatures using the existing pinned-primary-key policy, offline."""
from contextlib import contextmanager
from pathlib import Path
import re
import tempfile

from candidate import common_version  # Establish the shared embedded-tool import path.
from release_bundle import fingerprint, gpg, valid_signature


def sign(path, signing_home, primary_fingerprint):
    fingerprint(primary_fingerprint)
    gpg(signing_home, '--armor', '--local-user', primary_fingerprint,
        '--output', str(path) + '.asc', '--detach-sign', path)


@contextmanager
def verifier(public_keyring, primary_fingerprint):
    fingerprint(primary_fingerprint)
    data = Path(public_keyring).read_bytes()
    if not re.fullmatch(rb'-----BEGIN PGP PUBLIC KEY BLOCK-----[\r\n]+[A-Za-z0-9+/=:\r\n ._-]+-----END PGP PUBLIC KEY BLOCK-----\s*', data):
        raise ValueError('Verification requires an armored public-only key export')
    with tempfile.TemporaryDirectory(prefix='zg-package-verify-') as temporary:
        home = Path(temporary)
        home.chmod(0o700)
        gpg(home, '--no-autostart', '--import', public_keyring)

        def verify(path):
            status = gpg(home, '--no-autostart', '--status-fd', '1', '--verify',
                         str(path) + '.asc', path).decode()
            valid_signature(status, primary_fingerprint)

        yield verify

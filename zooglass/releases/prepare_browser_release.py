#!/usr/bin/env python3
"""Sign browser downloads for a verified coordinated candidate. No registry access."""
import argparse
import os
from pathlib import Path
import tempfile

from browser_candidate import RELEASE, check_purpose, freeze, verify
from publisher_environment import PUBLISHER_TOKENS
from release import source_identity
from signed_package import verify_package


def prepare(package, package_sha256, public_keyring, primary_fingerprint, signing_home, output):
    if any(os.environ.get(key) for key in PUBLISHER_TOKENS):
        raise ValueError('Unset publisher credentials before signing')
    package, public_keyring, signing_home, output = (
        Path(path).resolve() for path in (package, public_keyring, signing_home, output))
    for path in (package, public_keyring, signing_home):
        if output.is_relative_to(path) or path.is_relative_to(output):
            raise ValueError('Browser output must be separate from package and signing inputs')
    if output.exists():
        raise FileExistsError(output)

    def checked_package():
        return verify_package(package, package_sha256, public_keyring, primary_fingerprint)

    signed = checked_package()
    check_purpose(signed['version'], RELEASE)
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as temporary:
        transfer = Path(temporary) / 'browser'
        pin = freeze(package, signed, signing_home, primary_fingerprint, transfer, purpose=RELEASE)
        value = verify(transfer, pin, purpose=RELEASE)
        if (value['signedPackageSha256'] != package_sha256 or checked_package() != signed
                or source_identity()['commit'] != signed['sourceCommit']):
            raise ValueError('Package or source changed during browser signing')
        transfer.rename(output)
    return pin


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('package', 'public-keyring', 'signing-home', 'output'):
        parser.add_argument('--' + name, type=Path, required=True)
    for name in ('package-sha256', 'primary-fingerprint'):
        parser.add_argument('--' + name, required=True)
    print(prepare(**vars(parser.parse_args())))

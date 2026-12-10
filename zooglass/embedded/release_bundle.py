#!/usr/bin/env python3
"""Freeze and verify signed Maven payloads; never upload, build or resolve dependencies."""
import argparse
from hashlib import new as hash_new
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
from zipfile import ZipFile

from archives import write_archive
from compatibility import verify_compatibility
from compatibility_manifest import digest, inventory, write_json
from coordinates import GROUP, NAME, validate_version
from release import compare_candidates, payload_names, verify_candidate

CHECKSUMS = ('md5', 'sha1', 'sha256', 'sha512')
EVIDENCE = {'candidate.json', 'compatibility.json', 'reproducibility.json', 'release-notes.md', 'public-key.asc'}


def fingerprint(value):
    if not isinstance(value, str) or not re.fullmatch(r'(?:[A-F0-9]{40}|[A-F0-9]{64})', value):
        raise ValueError('Use the full uppercase primary signing-key fingerprint')
    return value


def valid_signature(status, expected):
    """Accept a signing subkey only when GPG binds it to the pinned primary key."""
    fingerprint(expected)
    records = [line.removeprefix('[GNUPG:] ').split() for line in status.splitlines()
               if line.startswith('[GNUPG:] ')]
    failures = {'BADSIG', 'ERRSIG', 'EXPSIG', 'EXPKEYSIG', 'REVKEYSIG', 'NO_PUBKEY', 'NODATA', 'FAILURE', 'ERROR'}
    if any(record and record[0] in failures for record in records):
        raise ValueError('GPG rejected the detached signature')
    valid = [record for record in records if record and record[0] == 'VALIDSIG']
    if len(valid) != 1 or len(valid[0]) != 11 or valid[0][-1] != expected:
        raise ValueError('Signature does not identify the approved primary key')


def gpg(home, *args):
    result = subprocess.run(['gpg', '--batch', '--no-tty', '--homedir', str(home),
                             '--no-auto-key-retrieve', '--no-auto-key-import', *map(str, args)],
                            capture_output=True, timeout=60,
                            env={key: value for key, value in os.environ.items()
                                 if key != 'ZOOGLASS_CENTRAL_TOKEN'})
    if result.returncode:
        raise ValueError('GPG operation failed (exit ' + str(result.returncode) + ')')
    return result.stdout


def maven_prefix(coordinates):
    version = validate_version(coordinates.get('version'), release=True)
    if coordinates != {'groupId': GROUP, 'artifactId': NAME, 'version': version}:
        raise ValueError('Unexpected release coordinates')
    return GROUP.replace('.', '/') + '/' + NAME + '/' + version + '/'


def verify_bundle(directory, manifest_sha256, public_keyring, primary_fingerprint):
    """Offline verification trusts only an independently retained manifest/key identity."""
    directory = Path(directory)
    fingerprint(primary_fingerprint)
    if not re.fullmatch('[a-f0-9]{64}', manifest_sha256) or digest(directory / 'manifest.json') != manifest_sha256:
        raise ValueError('Final bundle manifest differs from its independent pin')
    value = json.loads((directory / 'manifest.json').read_text())
    required = {'format', 'coordinates', 'source', 'bundleSha256', 'candidateManifestSha256',
                'payload', 'dependencies', 'files', 'primaryFingerprint'}
    if set(value) != required or value['format'] != 1 or value['primaryFingerprint'] != primary_fingerprint:
        raise ValueError('Invalid final release manifest')
    prefix = maven_prefix(value['coordinates'])
    names = payload_names(value['coordinates']['version'])
    expected_files = {'bundle.zip'} | {'evidence/' + name for name in EVIDENCE}
    if set(value['files']) != expected_files or inventory(directory, {'manifest.json'}) != value['files']:
        raise ValueError('Final bundle file inventory or hashes changed')
    if digest(directory / 'bundle.zip') != value['bundleSha256']:
        raise ValueError('Maven bundle hash changed')
    candidate_path = directory / 'evidence/candidate.json'
    candidate = json.loads(candidate_path.read_text())
    if digest(candidate_path) != value['candidateManifestSha256'] or any(
            candidate[key] != value[key] for key in ['coordinates', 'source', 'payload', 'dependencies']):
        raise ValueError('Frozen candidate identity differs')
    if set(value['payload']) != names:
        raise ValueError('Unexpected Maven payload')
    compatibility = json.loads((directory / 'evidence/compatibility.json').read_text())
    rebuild = json.loads((directory / 'evidence/reproducibility.json').read_text())
    if compatibility.get('status') != 'passed' or compatibility.get('candidateManifestSha256') != value['candidateManifestSha256']:
        raise ValueError('Compatibility evidence is not bound to this candidate')
    if rebuild.get('source') != value['source']['commit'] or rebuild.get('payload') != value['payload']:
        raise ValueError('Reproducibility evidence differs from candidate')
    expected_entries = {prefix + name + suffix for name in names
                        for suffix in ['', '.asc', *('.' + algorithm for algorithm in CHECKSUMS)]}
    with ZipFile(directory / 'bundle.zip') as archive:
        if len(archive.namelist()) != len(expected_entries) or set(archive.namelist()) != expected_entries:
            raise ValueError('Unexpected Maven ZIP inventory')
        entries = {name: archive.read(name) for name in expected_entries}
    with tempfile.TemporaryDirectory() as temporary:
        home = Path(temporary) / 'gpg'
        home.mkdir(mode=0o700)
        public_data = Path(public_keyring).read_bytes()
        if not re.fullmatch(rb'-----BEGIN PGP PUBLIC KEY BLOCK-----[\r\n]+[A-Za-z0-9+/=:\r\n ._-]+-----END PGP PUBLIC KEY BLOCK-----\s*', public_data):
            raise ValueError('Verification requires an armored public-only key export')
        # Verification is isolated from the maintainer keyring and all network key discovery.
        gpg(home, '--no-autostart', '--import', public_keyring)
        frozen_key = directory / 'evidence/public-key.asc'
        if frozen_key.read_bytes() != public_data:
            raise ValueError('Frozen public key differs from supplied verification key')
        for name in sorted(names):
            data = entries[prefix + name]
            if hash_new('sha256', data).hexdigest() != value['payload'][name]:
                raise ValueError('Maven payload differs from frozen candidate')
            for algorithm in CHECKSUMS:
                if entries[prefix + name + '.' + algorithm] != (hash_new(algorithm, data).hexdigest() + '\n').encode():
                    raise ValueError('Invalid Maven checksum')
            payload, signature = Path(temporary) / name, Path(temporary) / (name + '.asc')
            payload.write_bytes(data)
            signature.write_bytes(entries[prefix + name + '.asc'])
            valid_signature(gpg(home, '--no-autostart', '--status-fd', '1', '--verify', signature, payload).decode(), primary_fingerprint)
    return value


def freeze_bundle(candidate, second_candidate, prepared, baseline_sha256, prepared_sha256,
                  release_notes, output, signing_home, primary_fingerprint):
    """Qualify before signing; retain small evidence, never service JARs or private keys."""
    candidate, output = Path(candidate).resolve(), Path(output).resolve()
    fingerprint(primary_fingerprint)
    if output.exists():
        raise ValueError('Final bundle destination must not exist')
    for protected in [candidate, Path(second_candidate).resolve(), Path(prepared).resolve(), Path(signing_home).resolve()]:
        if output.is_relative_to(protected) or protected.is_relative_to(output):
            raise ValueError('Bundle must be separate from candidate, evidence and signing keyring')
    notes = Path(release_notes).read_bytes()
    if not notes.strip():
        raise ValueError('Release notes must not be empty')
    current = verify_candidate(candidate)
    rebuild = compare_candidates(candidate, second_candidate)
    compatibility = verify_compatibility(candidate, prepared, baseline_sha256, prepared_sha256)
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent, prefix='signed-release-') as temporary:
        staged = Path(temporary) / 'bundle'
        evidence = staged / 'evidence'
        evidence.mkdir(parents=True)
        shutil.copyfile(candidate / 'manifest.json', evidence / 'candidate.json')
        write_json(evidence / 'compatibility.json', compatibility)
        write_json(evidence / 'reproducibility.json', rebuild)
        (evidence / 'release-notes.md').write_bytes(notes)
        key = gpg(signing_home, '--armor', '--export', primary_fingerprint)
        if not key.startswith(b'-----BEGIN PGP PUBLIC KEY BLOCK-----'):
            raise ValueError('Signing identity has no exported public key')
        (evidence / 'public-key.asc').write_bytes(key)
        entries = {}
        prefix = maven_prefix(current['coordinates'])
        for name in sorted(current['payload']):
            data = (candidate / 'payload' / name).read_bytes()
            if hash_new('sha256', data).hexdigest() != current['payload'][name]:
                raise ValueError('Candidate changed during signing')
            source = Path(temporary) / name
            signature = Path(temporary) / (name + '.asc')
            source.write_bytes(data)
            gpg(signing_home, '--armor', '--local-user', primary_fingerprint,
                '--output', signature, '--detach-sign', source)
            entries[prefix + name] = data
            entries[prefix + name + '.asc'] = signature.read_bytes()
            for algorithm in CHECKSUMS:
                entries[prefix + name + '.' + algorithm] = (hash_new(algorithm, data).hexdigest() + '\n').encode()
        write_archive(staged / 'bundle.zip', entries)
        manifest = {'format': 1, 'coordinates': current['coordinates'], 'source': current['source'],
                    'candidateManifestSha256': digest(evidence / 'candidate.json'), 'payload': current['payload'],
                    'dependencies': current['dependencies'], 'primaryFingerprint': primary_fingerprint, 'bundleSha256': digest(staged / 'bundle.zip'),
                    'files': inventory(staged)}
        write_json(staged / 'manifest.json', manifest)
        verify_bundle(staged, digest(staged / 'manifest.json'), evidence / 'public-key.asc', primary_fingerprint)
        staged.rename(output)
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    verify = commands.add_parser('verify')
    verify.add_argument('--directory', type=Path, required=True)
    verify.add_argument('--manifest-sha256', required=True)
    verify.add_argument('--public-keyring', type=Path, required=True)
    verify.add_argument('--primary-fingerprint', required=True)
    freeze = commands.add_parser('freeze')
    for name in ['candidate', 'second-candidate', 'prepared', 'release-notes', 'output', 'signing-home']:
        freeze.add_argument('--' + name, type=Path, required=True)
    for name in ['baseline-sha256', 'prepared-sha256', 'primary-fingerprint']:
        freeze.add_argument('--' + name, required=True)
    args = vars(parser.parse_args())
    command = args.pop('command')
    result = freeze_bundle(**args) if command == 'freeze' else verify_bundle(**args)
    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == '__main__':
    main()

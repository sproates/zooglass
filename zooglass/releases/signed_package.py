"""Freeze and verify both signed distributions; no build, upload or release promotion."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import shutil
import tempfile
from zipfile import ZipFile

from candidate import common_version, verify_service
from compatibility_manifest import check_pin, digest, inventory, write_json
from notices import checked_entries
from package_signatures import sign, verifier
from published_baseline import RECORD, required_record
from qualification import CHECKS, PENDING, validate_report, verify_report
from release_bundle import verify_bundle

FIELDS = {'format', 'version', 'tag', 'sourceCommit', 'primaryFingerprint',
          'embeddedManifestSha256', 'localQualificationSha256', 'compatibilityPreparationSha256',
          'status', 'releaseReady', 'pending', 'files'}


def service_files(version):
    return {f'zooglass-{version}.jar', f'zooglass-{version}-service.zip',
            f'zooglass-{version}-distribution.json', 'SHA256SUMS'}


def verify_service_files(directory, candidate):
    """Verify frozen archive contents without requiring the original source checkout."""
    version = candidate['version']
    names = service_files(version)
    hashes = {name: digest(directory / name) for name in names}
    checksums = ''.join(f'{hashes[name]}  {name}\n' for name in sorted(names - {'SHA256SUMS'}))
    if (directory / 'SHA256SUMS').read_bytes() != checksums.encode():
        raise ValueError('Service checksums differ from frozen assets')
    jar = f'zooglass-{version}.jar'
    archive_name = f'zooglass-{version}-service.zip'
    manifest = json.loads((directory / f'zooglass-{version}-distribution.json').read_text())
    if (set(manifest) != {'format', 'version', 'source', 'combinedManifestSha256', 'status', 'files', 'archiveEntries'}
            or manifest['format'] != 1 or manifest['version'] != version
            or manifest['source'] != candidate['source'] or manifest['status'] != 'unsigned-unqualified'
            or manifest['files'] != {name: hashes[name] for name in (jar, archive_name)}
            or candidate['service'] != {'file': jar, 'sha256': hashes[jar]}):
        raise ValueError('Service distribution identity differs from candidate')
    verify_service(directory / jar, version, candidate['source']['commit'])
    prefix = f'zooglass-{version}/'
    with ZipFile(directory / archive_name) as archive:
        checked_entries(archive)
        entries = {name: sha256(archive.read(name)).hexdigest() for name in archive.namelist()}
        if entries != manifest['archiveEntries'] or entries.get(prefix + jar) != hashes[jar]:
            raise ValueError('Service ZIP contents differ from its manifest')
        if json.loads(archive.read(prefix + 'candidate.json')) != candidate:
            raise ValueError('Archived service candidate identity differs')
    return hashes, manifest['combinedManifestSha256']


def verify_package(directory, manifest_sha256, public_keyring, primary_fingerprint):
    """Offline authenticity and consistency, not a claim of completed release qualification."""
    directory = Path(directory)
    check_pin(manifest_sha256)
    if digest(directory / 'manifest.json') != manifest_sha256:
        raise ValueError('Signed package manifest differs from independently retained pin')
    value = json.loads((directory / 'manifest.json').read_text())
    if (not isinstance(value, dict) or set(value) != FIELDS or value['format'] != 1
            or value['primaryFingerprint'] != primary_fingerprint
            or value['status'] != 'signed-local-qualified' or value['releaseReady'] is not False
            or value['pending'] != PENDING):
        raise ValueError('Invalid signed package identity or qualification scope')
    version = common_version(value['version'])
    if value['tag'] != 'v' + version:
        raise ValueError('Signed package tag differs from common version')
    if inventory(directory, {'manifest.json', 'manifest.json.asc'}) != value['files']:
        raise ValueError('Signed package inventory or bytes changed')
    with verifier(public_keyring, primary_fingerprint) as verify_signature:
        verify_signature(directory / 'manifest.json')
        verify_signature(directory / 'service/SHA256SUMS')
    embedded = verify_bundle(directory / 'embedded', value['embeddedManifestSha256'],
                             public_keyring, primary_fingerprint)
    expected_files = ({'embedded/manifest.json', 'combined-candidate.json', 'qualification/report.json',
                       'service/SHA256SUMS.asc'}
                      | {'embedded/' + name for name in embedded['files']}
                      | {'service/' + name for name in service_files(version)}
                      | {'qualification/logs/' + name + '.log' for name in CHECKS})
    if set(value['files']) != expected_files:
        raise ValueError('Unexpected signed package inventory')
    candidate = json.loads((directory / 'combined-candidate.json').read_text())
    if (candidate['version'] != version or candidate['tag'] != value['tag']
            or candidate['source']['commit'] != value['sourceCommit']
            or candidate['source'] != embedded['source']
            or embedded['coordinates'] != {'groupId': 'io.zooglass', 'artifactId': 'zooglass-embedded', 'version': version}
            or candidate['embeddedManifestSha256'] != embedded['candidateManifestSha256']
            or candidate['embeddedPayload'] != embedded['payload']):
        raise ValueError('Service and embedded distributions have different identities')
    distribution_files, combined_sha = verify_service_files(directory / 'service', candidate)
    if combined_sha != digest(directory / 'combined-candidate.json'):
        raise ValueError('Distribution is not bound to frozen combined candidate')
    report_path = directory / 'qualification/report.json'
    if digest(report_path) != value['localQualificationSha256']:
        raise ValueError('Local qualification report changed')
    record = required_record(version)
    check_pin(value['compatibilityPreparationSha256'])
    bound = {'version': version, 'sourceCommit': value['sourceCommit'],
             'combinedManifestSha256': combined_sha,
             'embeddedManifestSha256': embedded['candidateManifestSha256'],
             'baseline': {'coordinates': {'groupId': 'io.zooglass', 'artifactId': 'zooglass-embedded', 'version': '0.1.3'},
                          'sourceCommit': record['sourceCommit']},
             'distributionFiles': distribution_files, 'publishedRecordSha256': digest(RECORD),
             'baselineManifestSha256': record['baselineManifestSha256'],
             'preparedManifestSha256': value['compatibilityPreparationSha256'], 'tools': candidate['tools']}
    report = validate_report(json.loads(report_path.read_text()), bound, inventory(directory / 'qualification/logs'))
    if json.loads((directory / 'embedded/evidence/compatibility.json').read_text()) != report['embedded']:
        raise ValueError('Signed library compatibility differs from local qualification')
    return value


def freeze_package(candidate, prepared, prepared_sha256, qualification, qualification_sha256,
                   embedded_bundle, embedded_manifest_sha256, output, signing_home, primary_fingerprint):
    candidate, prepared, qualification, embedded_bundle, output, signing_home = (
        Path(p).resolve() for p in (candidate, prepared, qualification, embedded_bundle, output, signing_home))
    if output.exists():
        raise ValueError('Use a new signed package destination')
    for protected in (candidate, prepared, qualification, embedded_bundle, signing_home):
        if output.is_relative_to(protected) or protected.is_relative_to(output):
            raise ValueError('Signed package must be separate from frozen inputs and signing home')
    report = verify_report(qualification, candidate, prepared, prepared_sha256, qualification_sha256)
    keyring = embedded_bundle / 'evidence/public-key.asc'
    embedded = verify_bundle(embedded_bundle, embedded_manifest_sha256, keyring, primary_fingerprint)
    if (embedded['candidateManifestSha256'] != report['inputs']['embeddedManifestSha256']
            or embedded['source']['commit'] != report['inputs']['sourceCommit']):
        raise ValueError('Signed library belongs to a different qualified candidate')
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent, prefix='combined-signed-') as temporary:
        staged = Path(temporary) / 'package'
        staged.mkdir()
        shutil.copytree(embedded_bundle, staged / 'embedded')
        shutil.copytree(candidate / 'distribution', staged / 'service')
        shutil.copytree(qualification, staged / 'qualification')
        shutil.copyfile(candidate / 'combined/manifest.json', staged / 'combined-candidate.json')
        sign(staged / 'service/SHA256SUMS', signing_home, primary_fingerprint)
        value = {'format': 1, 'version': report['inputs']['version'], 'tag': 'v' + report['inputs']['version'],
                 'sourceCommit': report['inputs']['sourceCommit'], 'primaryFingerprint': primary_fingerprint,
                 'embeddedManifestSha256': embedded_manifest_sha256, 'localQualificationSha256': qualification_sha256,
                 'compatibilityPreparationSha256': prepared_sha256,
                 'status': 'signed-local-qualified', 'releaseReady': False, 'pending': PENDING,
                 'files': inventory(staged)}
        write_json(staged / 'manifest.json', value)
        sign(staged / 'manifest.json', signing_home, primary_fingerprint)
        verify_package(staged, digest(staged / 'manifest.json'), keyring, primary_fingerprint)
        # Freeze must not turn a moving source/evidence directory into a qualified release.
        if verify_report(qualification, candidate, prepared, prepared_sha256, qualification_sha256) != report:
            raise ValueError('Qualification inputs changed while freezing')
        verify_bundle(embedded_bundle, embedded_manifest_sha256, keyring, primary_fingerprint)
        staged.rename(output)
    return value


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    verify = commands.add_parser('verify')
    for name in ('directory', 'public-keyring'):
        verify.add_argument('--' + name, type=Path, required=True)
    for name in ('manifest-sha256', 'primary-fingerprint'):
        verify.add_argument('--' + name, required=True)
    freeze = commands.add_parser('freeze')
    for name in ('candidate', 'prepared', 'qualification', 'embedded-bundle', 'output', 'signing-home'):
        freeze.add_argument('--' + name, type=Path, required=True)
    for name in ('prepared-sha256', 'qualification-sha256', 'embedded-manifest-sha256', 'primary-fingerprint'):
        freeze.add_argument('--' + name, required=True)
    args = vars(parser.parse_args())
    command = args.pop('command')
    result = freeze_package(**args) if command == 'freeze' else verify_package(**args)
    print(json.dumps({'version': result['version'], 'releaseReady': False,
                      'manifestSha256': digest(Path(args.get('output', args.get('directory'))) / 'manifest.json')}, sort_keys=True))


if __name__ == '__main__':
    main()

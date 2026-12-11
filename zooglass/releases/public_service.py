"""Verify unauthenticated GitHub downloads and exercise their signed service archive."""
from pathlib import Path
import subprocess
import sys
from zipfile import ZipFile

from admission import decode, require, verification_environment
from compatibility_manifest import inventory
from notices import checked_entries
from qualification import CHECKS
from release_page import expected_body
from release_assets import encoded, pin, verify_assets

SMOKE = '''
import json, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from signed_package import verify_package
from service_checks import run_archive_checks
package, package_pin, keyring, fingerprint, logs = sys.argv[2:]
package = Path(package)
before = verify_package(package, package_pin, Path(keyring), fingerprint)
checks = run_archive_checks(package / 'service' / ('zooglass-' + before['version'] + '-service.zip'),
                            before['version'], Path(logs))
if verify_package(package, package_pin, Path(keyring), fingerprint) != before:
    raise ValueError('Downloaded signed package changed during service checks')
print(json.dumps(checks))
'''


def smoke(package, admitted, logs):
    environment = verification_environment()
    # Candidate admission needs the HA agent; standalone downloaded services do not.
    environment.pop('ZOOGLASS_HA_FAULT_AGENT_DIRECTORY', None)
    result = subprocess.run([sys.executable, '-I', '-c', SMOKE, str(Path(__file__).parent),
                             str(package), admitted.package_sha256, str(admitted.keyring),
                             admitted.fingerprint, str(logs)], check=True, capture_output=True,
                            text=True, timeout=600, env=environment)
    checks = decode(result.stdout)
    require(checks == [{'name': name, 'status': 'passed'} for name in CHECKS], 'Incomplete public service checks')
    return checks


def public_identity(github, manifest, notes, *, assets_pin=None, body=None):
    tag = 'v' + manifest['version']
    release = github.get_public_release(tag)
    require(isinstance(release, dict) and release.get('draft') is False
            and release.get('prerelease') is False and release.get('tag_name') == tag
            and type(release.get('id')) is int and 0 < release['id'] < 2**63
            and release.get('name') == 'ZooGlass ' + manifest['version']
            and release.get('body') == expected_body(release, notes, manifest, assets_pin, body),
            'Public GitHub release identity differs')
    require(github.get_public_tag(tag) == manifest['sourceCommit'], 'Public release tag source differs')
    rows = github.list_public_assets(release['id'])
    require(isinstance(rows, list) and len(rows) == len(manifest['files']),
            'Public GitHub asset inventory differs')
    observed, identifiers = {}, set()
    for row in rows:
        require(isinstance(row, dict), 'Public GitHub asset entry is invalid')
        name, identifier = row.get('name'), row.get('id')
        require(isinstance(name, str) and name in manifest['files'] and name not in observed
                and type(identifier) is int and 0 < identifier < 2**63 and identifier not in identifiers,
                'Public GitHub asset name or ID differs')
        require(row.get('state') == 'uploaded' and type(row.get('size')) is int
                and row['size'] == manifest['files'][name]['size'], 'Public GitHub asset state or size differs')
        observed[name] = {'id': identifier, 'size': row['size']}
        identifiers.add(identifier)
    return {'releaseId': release['id'], 'assets': observed}


def verify_public_service(admitted, handoff, assets, assets_sha256, output, *, github=None, body=None):
    if github is None:
        from github_client import GitHubClient
        github = GitHubClient()
    assets, output = Path(assets).resolve(), Path(output).absolute()
    for source in (*admitted.input_paths, assets, Path(handoff)):
        require(not output.resolve().is_relative_to(Path(source).resolve())
                and not Path(source).resolve().is_relative_to(output.resolve()), 'Public evidence must be separate from inputs')
    manifest = verify_assets(admitted, handoff, assets, assets_sha256)
    tag = 'v' + manifest['version']
    notes = (assets / 'release-notes.md').read_text()

    output.mkdir(parents=True, exist_ok=False)
    report = {'format': 1, 'status': 'failed', 'releaseReady': False,
              'scope': 'public-github-service-download', 'version': manifest['version'],
              'sourceCommit': manifest['sourceCommit'], 'packageSha256': admitted.package_sha256,
              'assetsManifestSha256': assets_sha256, 'repository': 'sproates/zooglass',
              'pending': ['central-public-verification', 'documentation-activation', 'documentation-public-verification',
                          'website-latest', 'github-latest', 'closeout']}
    phase = 'public-identity'
    try:
        identity = public_identity(github, manifest, notes, assets_pin=assets_sha256, body=body)
        report.update(identity)
        downloads = output / 'downloads'
        downloads.mkdir()
        phase = 'public-downloads'
        for name, expected in manifest['files'].items():
            raw = github.download_public_asset(tag, name)
            require(isinstance(raw, bytes) and len(raw) == expected['size'] and pin(raw) == expected['sha256'],
                    'Public release asset differs: ' + name)
            (downloads / name).write_bytes(raw)
        phase = 'signed-service-checks'
        package = output / 'package'
        with ZipFile(downloads / f"zooglass-{manifest['version']}-release-package.zip") as archive:
            checked_entries(archive)
            archive.extractall(package)
        report['checks'] = smoke(package, admitted, output / 'logs')
        phase = 'final-public-identity'
        require(public_identity(github, manifest, notes, assets_pin=assets_sha256, body=body) == identity, 'Public release changed during verification')
        verify_assets(admitted, handoff, assets, assets_sha256)
        report['status'] = 'passed'
    except Exception as error:
        report['failure'] = {'phase': phase, 'kind': type(error).__name__}
        raise
    finally:
        report['files'] = inventory(output)
        (output / 'report.json').write_bytes(encoded(report))
    return report

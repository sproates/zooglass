"""Revalidate retained public service qualification without rerunning its six checks."""
from hashlib import file_digest
from pathlib import Path, PurePosixPath
import stat

from admission import decode, fields, pinned, require
from qualification import CHECKS
from release_assets import MAX_ASSET, verify_assets
from signed_package import verify_package

PENDING = ['central-public-verification', 'documentation-activation', 'documentation-public-verification',
           'website-latest', 'github-latest', 'closeout']
FIELDS = {'format', 'status', 'releaseReady', 'scope', 'version', 'sourceCommit', 'packageSha256',
          'assetsManifestSha256', 'repository', 'pending', 'releaseId', 'assets', 'checks', 'files'}


def pending_checks(version):
    if version == '0.1.4':
        return PENDING.copy()
    return ['central-public-verification', 'browser-public-verification',
            'documentation-activation', 'documentation-public-verification',
            'website-latest', 'github-latest', 'npm-latest', 'closeout']


def regular_inventory(root):
    require(stat.S_ISDIR(root.lstat().st_mode), 'Expected regular public evidence directory')
    result, directories = {}, set()
    for path in root.rglob('*'):
        mode = path.lstat().st_mode
        require(stat.S_ISREG(mode) or stat.S_ISDIR(mode), 'Public evidence contains a non-regular entry')
        relative = path.relative_to(root).as_posix()
        if stat.S_ISDIR(mode):
            directories.add(relative)
        else:
            require(path.stat().st_size <= MAX_ASSET, 'Public evidence file exceeds size bound')
            with path.open('rb') as stream:
                result[relative] = file_digest(stream, 'sha256').hexdigest()
        require(len(result) + len(directories) <= 2048, 'Public evidence inventory exceeds bound')
    expected_dirs = {str(parent) for name in result for parent in PurePosixPath(name).parents if str(parent) != '.'}
    require(directories == expected_dirs, 'Unexpected empty public evidence directory')
    return result


def verify_report(admitted, handoff, assets, assets_pin, output, report_pin):
    """A separately retained report pin is required; a self-hashed report is not approval."""
    output, assets = Path(output), Path(assets)
    report = decode(pinned(output / 'report.json', report_pin))
    fields(report, FIELDS)
    manifest = verify_assets(admitted, handoff, assets, assets_pin)
    identity = {'format': 1, 'status': 'passed', 'releaseReady': False,
                'scope': 'public-github-service-download', 'version': manifest['version'],
                'sourceCommit': manifest['sourceCommit'], 'packageSha256': admitted.package_sha256,
                'assetsManifestSha256': assets_pin, 'repository': 'sproates/zooglass', 'pending': pending_checks(manifest['version']),
                'checks': [{'name': name, 'status': 'passed'} for name in CHECKS]}
    require(all(type(report[key]) is type(value) and report[key] == value for key, value in identity.items()),
            'Public service report identity, scope or completed checks differ')
    require(type(report['releaseId']) is int and 0 < report['releaseId'] < 2**63,
            'Invalid public service release ID')
    fields(report['assets'], manifest['files'])
    ids = set()
    for name, item in report['assets'].items():
        fields(item, ('id', 'size'))
        require(type(item['id']) is int and 0 < item['id'] < 2**63 and item['id'] not in ids
                and type(item['size']) is int and item['size'] == manifest['files'][name]['size'],
                'Public service asset identity differs')
        ids.add(item['id'])
    actual = regular_inventory(output)
    actual.pop('report.json')
    require(report['files'] == actual, 'Retained public service files changed')
    package = output / 'package'
    verify_package(package, admitted.package_sha256, admitted.keyring, admitted.fingerprint)
    package_files = regular_inventory(package)
    require(package_files == regular_inventory(admitted.package), 'Retained extracted package differs from frozen package')
    expected = ({'downloads/' + name: value['sha256'] for name, value in manifest['files'].items()}
                | {'package/' + name: value for name, value in package_files.items()})
    log_names = {'logs/' + name + '.log' for name in CHECKS}
    require(set(actual) == set(expected) | log_names and all(actual[name] == value for name, value in expected.items()),
            'Public service download/package/log inventory differs')
    require(all((output / name).stat().st_size > 0 for name in log_names), 'Missing public service check output')
    require(regular_inventory(output) == actual | {'report.json': report_pin},
            'Public service evidence changed during verification')
    pinned(output / 'report.json', report_pin)
    return report

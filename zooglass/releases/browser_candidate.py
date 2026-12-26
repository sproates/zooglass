"""Bind reproducible browser downloads to a signed coordinated package."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from candidate import common_version, verify_service
from compatibility_manifest import check_pin, digest, inventory, write_json
from package_signatures import sign, verifier
from release import source_identity

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from clients.browser.release.prepare import NAME, prepare

PURPOSE = 'browser-rehearsal-only'
RELEASE = 'browser-release-candidate'


def check_purpose(version, purpose):
    if purpose not in (PURPOSE, RELEASE) or (purpose == RELEASE and version == '0.1.4'):
        raise ValueError('No public browser distribution for this release')


def filenames(version):
    return [f'zooglass-browser-{version}.{suffix}' for suffix in ('tgz', 'zip')]


def tools():
    def version(*args):
        return subprocess.check_output(args, cwd=ROOT, text=True, timeout=30).strip()
    return {'node': version('node', '--version'), 'npm': version('npm', '--version'),
            'typescript': version('node', 'workbench/node_modules/typescript/bin/tsc', '--version')}


def payload(directory, version):
    names = filenames(version)
    if set(inventory(directory)) != {*names, 'SHA256SUMS'}:
        raise ValueError('Unexpected browser downloads')
    files = {name: {'sha256': digest(directory / name), 'bytes': (directory / name).stat().st_size}
             for name in names}
    sums = ''.join(f"{files[name]['sha256']}  {name}\n" for name in names)
    if (directory / 'SHA256SUMS').read_bytes() != sums.encode():
        raise ValueError('Browser checksums differ')
    return files


def verify(directory, pin, *, purpose=PURPOSE):
    """The caller retains the manifest pin outside the transferred directory."""
    check_pin(pin)
    manifest = directory / 'manifest.json'
    if digest(manifest) != pin:
        raise ValueError('Browser manifest differs from retained pin')
    value = json.loads(manifest.read_text())
    version = common_version(value['version'])
    check_purpose(version, purpose)
    if (type(value['format']) is not int or value['format'] != 1
            or value['purpose'] != purpose or value['package'] != NAME
            or value['tag'] != 'v' + version or value['releaseReady'] is not False):
        raise ValueError('Invalid browser candidate identity')
    check_pin(value['signedPackageSha256'])
    check_pin(value['combinedManifestSha256'])
    expected = {'manifest.json', 'manifest.json.asc', 'public-key.asc', 'service.jar',
                'downloads/SHA256SUMS', *('downloads/' + n for n in filenames(version))}
    if set(inventory(directory)) != expected:
        raise ValueError('Unexpected browser candidate inventory')
    if (digest(directory / 'public-key.asc') != value['keySha256']
            or digest(directory / 'service.jar') != value['serviceSha256']
            or payload(directory / 'downloads', version) != value['files']):
        raise ValueError('Browser candidate inputs changed')
    with verifier(directory / 'public-key.asc', value['primaryFingerprint']) as verify_signature:
        verify_signature(manifest)
    verify_service(directory / 'service.jar', version, value['sourceCommit'])
    return value


def freeze(package, signed, home, primary, output, *, purpose=PURPOSE):
    """Use the verified Java package and its signing identity."""
    version = common_version(signed['version'])
    check_purpose(version, purpose)
    identity = source_identity()
    package_pin = digest(package / 'manifest.json')
    combined = package / 'combined-candidate.json'
    candidate = json.loads(combined.read_text())
    if (identity != candidate['source'] or identity['commit'] != signed['sourceCommit']
            or candidate['version'] != version or signed['primaryFingerprint'] != primary
            or digest(combined) != signed['files']['combined-candidate.json']
            or json.loads((package / 'manifest.json').read_text()) != signed):
        raise ValueError('Browser sources differ from signed package')
    if output.exists():
        raise FileExistsError(output)
    with tempfile.TemporaryDirectory(dir=output.parent) as temp:
        staged = Path(temp) / 'transfer'
        staged.mkdir()
        downloads = staged / 'downloads'
        second = Path(temp) / 'second'
        toolchain = tools()
        prepare(version, downloads)
        prepare(version, second)
        files = payload(downloads, version)
        if (files != payload(second, version) or tools() != toolchain
                or source_identity() != identity):
            raise ValueError('Browser preparations differ')
        key = staged / 'public-key.asc'
        shutil.copyfile(package / 'embedded/evidence/public-key.asc', key)
        shutil.copyfile(package / 'service' / f'zooglass-{version}.jar', staged / 'service.jar')
        if (digest(package / 'manifest.json') != package_pin
                or digest(combined) != signed['files']['combined-candidate.json']
                or digest(key) != signed['files']['embedded/evidence/public-key.asc']
                or digest(staged / 'service.jar') != candidate['service']['sha256']):
            raise ValueError('Package changed before browser signing')
        manifest = staged / 'manifest.json'
        write_json(manifest, {
            'format': 1, 'purpose': purpose, 'releaseReady': False,
            'version': version, 'tag': signed['tag'], 'package': NAME,
            'sourceCommit': identity['commit'], 'tools': toolchain, 'files': files,
            'primaryFingerprint': primary, 'keySha256': digest(key),
            'serviceSha256': candidate['service']['sha256'],
            'combinedManifestSha256': digest(combined),
            'signedPackageSha256': package_pin,
        })
        sign(manifest, home, primary)
        pin = digest(manifest)
        verify(staged, pin, purpose=purpose)
        staged.rename(output)
        return pin

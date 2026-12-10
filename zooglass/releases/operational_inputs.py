"""Prepare and pin the extracted service for bounded operational checks."""
import argparse
import json
import os
import re
import shutil
from pathlib import Path
import subprocess
from zipfile import ZipFile

from candidate import verify as verify_candidate
from distribution import verify as verify_distribution
from compatibility_manifest import check_pin, digest, inventory, write_json
from notices import checked_entries

ROOT = Path(__file__).resolve().parents[2]
WORKBENCH = ROOT / 'workbench'


def candidate_identity(candidate):
    value = verify_candidate(candidate / 'combined', candidate / 'first', candidate / 'second')
    files = verify_distribution(candidate / 'distribution', candidate / 'combined',
                                candidate / 'first', candidate / 'second')
    return {'version': value['version'], 'sourceCommit': value['source']['commit'],
            'combinedManifestSha256': digest(candidate / 'combined/manifest.json'),
            'distributionFiles': files, 'serviceSha256': value['service']['sha256']}


def prepare(candidate, output):
    candidate, output = Path(candidate).resolve(), Path(output).resolve()
    if output.is_relative_to(candidate) or candidate.is_relative_to(output):
        raise ValueError('Operational preparation must be separate from candidate inputs')
    bound = candidate_identity(candidate)
    output.mkdir(parents=True, exist_ok=False)
    name = f"zooglass-{bound['version']}"
    with ZipFile(candidate / 'distribution' / (name + '-service.zip')) as archive:
        checked_entries(archive)
        # Only the executable is needed; do not copy a development target JAR.
        (output / 'service.jar').write_bytes(archive.read(name + '/' + name + '.jar'))
    if digest(output / 'service.jar') != bound['serviceSha256']:
        raise ValueError('Extracted service differs from candidate')
    if candidate_identity(candidate) != bound:
        raise ValueError('Candidate changed during extraction')
    write_json(output / 'manifest.json', {'format': 1, 'inputs': bound,
                                         'files': inventory(output)})
    return digest(output / 'manifest.json')


def verify(prepared, pin, candidate):
    check_pin(pin)
    if digest(prepared / 'manifest.json') != pin:
        raise ValueError('Operational preparation differs from retained pin')
    value = json.loads((prepared / 'manifest.json').read_text())
    bound = candidate_identity(candidate)
    expected = {'format': 1, 'inputs': bound, 'files': {'service.jar': bound['serviceSha256']}}
    if value != expected or inventory(prepared, {'manifest.json'}) != expected['files']:
        raise ValueError('Operational artifact inventory or candidate differs')
    return bound


def environment(prepared, bound):
    if os.environ.get('ZOOGLASS_CENTRAL_TOKEN'):
        raise ValueError('Unset publisher credentials before operational qualification')
    return dict(os.environ, ZOOGLASS_RELEASE_JAR=str(prepared / 'service.jar'),
                ZOOGLASS_RELEASE_JAR_SHA256=bound['serviceSha256'])


def require_images(identity):
    images = identity.get('images')
    if not isinstance(images, dict) or set(images) != {'postgres', 'jre', 'node', 'haproxy'}:
        raise ValueError('Incomplete prepared HA image inventory')
    for image in images.values():
        if not isinstance(image, str) or not re.fullmatch(r'[a-z0-9][a-z0-9./:_-]*@sha256:[0-9a-f]{64}', image):
            raise ValueError('Expected a digest-pinned fixture image')
        try:
            subprocess.run(['docker', 'image', 'inspect', image], check=True, timeout=30,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except (OSError, subprocess.SubprocessError):
            raise ValueError('Required fixture image is not prepared; pull pinned images explicitly before qualification') from None


def selected_java_identity():
    # Match both host service launchers: JAVA_HOME wins over PATH. Record the
    # actual selection rather than attributing another installed JDK's version.
    home = os.environ.get('JAVA_HOME')
    executable = str(Path(home) / 'bin/java') if home else shutil.which('java')
    if not executable or not Path(executable).is_absolute():
        raise ValueError('Host Java must resolve to an absolute executable')
    return {'executable': str(Path(executable).resolve()),
            'version': subprocess.check_output([executable, '--version'], text=True, timeout=10).strip()}


def harness_identity():
    # Include sources for all imported helpers, the compiled HA tree, installed
    # runtime dependencies and the release check implementation itself.
    hashes = {}
    for relative in ('workbench/src', 'workbench/test', 'workbench/dist',
                     'zooglass/releases', 'zooglass/scripts', 'clients/node/src', 'clients/node/dist'):
        for path in sorted((ROOT / relative).rglob('*')):
            if path.is_file() and path.suffix in ('.ts', '.js', '.mjs', '.py', '.json') and '__pycache__' not in path.parts:
                hashes[path.relative_to(ROOT).as_posix()] = digest(path)
    for name in ('package.json', 'package-lock.json', 'scripts/prepare-ha.js'):
        hashes['workbench/' + name] = digest(WORKBENCH / name)
    packages = ['ws', 'tsx', 'esbuild']
    packages.extend('@esbuild/' + p.name for p in (WORKBENCH / 'node_modules/@esbuild').iterdir() if p.is_dir())
    for name in packages:
        directory = WORKBENCH / 'node_modules' / name
        if not (directory / 'package.json').is_file():
            raise ValueError('Missing prepared runtime dependency')
        for path in sorted(directory.rglob('*')):
            if path.is_file():
                hashes['dependencies/' + name + '/' + path.relative_to(directory).as_posix()] = digest(path)
    for name in ('package.json', 'package-lock.json', 'tsconfig.json'):
        hashes['clients/node/' + name] = digest(ROOT / 'clients/node' / name)
    identity = json.loads((WORKBENCH / 'dist/ha-prepared.json').read_text())
    return {'files': hashes, 'haPreparation': identity,
            'node': subprocess.check_output(['node', '--version'], text=True, timeout=10).strip(),
            'java': selected_java_identity()}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--candidate', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    print('Operational preparation SHA-256: ' + prepare(args.candidate, args.output))

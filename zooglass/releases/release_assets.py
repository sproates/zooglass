"""Freeze exact GitHub assets from an admitted signed package and documentation bundle."""
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import tempfile

from admission import decode, pinned, read, require
from archives import write_archive
from compatibility_manifest import inventory
from signed_package import verify_package

REPOSITORY = 'sproates/zooglass'
MAX_ASSET = 128 * 1024 * 1024


def encoded(value):
    return (json.dumps(value, sort_keys=True, indent=2) + '\n').encode()


def pin(raw):
    return sha256(raw).hexdigest()


def material(admitted, handoff):
    signed = verify_package(admitted.package, admitted.package_sha256,
                            admitted.keyring, admitted.fingerprint)
    require(signed['version'] == admitted.summary['version']
            and signed['sourceCommit'] == admitted.summary['sourceCommit'], 'Package admission changed')
    version = signed['version']
    handoff = Path(handoff)
    docs = admitted.summary['documentation']
    manifest = decode(pinned(handoff / 'handoff.json', docs['handoffSha256']))
    entries = [entry for entry in manifest['editions'] if entry['version'] == version]
    require(len(entries) == 1, 'Missing or duplicate release documentation')
    edition = entries[0]
    require(edition['bundle'] == f'editions/{version}/content.zip'
            and edition['sha256'] == docs['bundleSha256'], 'Documentation admission changed')
    documentation = read(handoff / edition['bundle'], MAX_ASSET)
    require(pin(documentation) == edition['sha256'], 'Documentation bundle changed')
    package_files = inventory(admitted.package)
    package_bytes = {name: read(admitted.package / name, MAX_ASSET) for name in package_files}
    require({name: pin(raw) for name, raw in package_bytes.items()} == package_files, 'Package changed while reading')
    archive = BytesIO()
    write_archive(archive, package_bytes)
    files = {name.removeprefix('service/'): raw for name, raw in package_bytes.items() if name.startswith('service/')}
    files[f'zooglass-{version}-release-package.zip'] = archive.getvalue()
    files[f'zooglass-{version}-documentation.zip'] = documentation
    files['release-notes.md'] = package_bytes['embedded/evidence/release-notes.md']
    files['release-signing-key.asc'] = package_bytes['embedded/evidence/public-key.asc']
    require(pin(files['release-notes.md']) == admitted.summary['releaseNotesSha256'], 'Release notes changed')
    embedded = decode(package_bytes['embedded/manifest.json'])
    base = f'https://github.com/{REPOSITORY}/releases/download/v{version}/'
    index = {'format': 1, 'version': version, 'tag': 'v' + version,
             'sourceCommit': signed['sourceCommit'], 'packageSha256': admitted.package_sha256,
             'embedded': {'coordinates': embedded['coordinates'], 'bundleSha256': embedded['bundleSha256']},
             'documentation': {key: edition[key] for key in
                               ('guideSourceCommit', 'documentationRevision')} | {'bundleSha256': edition['sha256']},
             'releaseNotesSha256': admitted.summary['releaseNotesSha256'],
             'assets': {name: {'sha256': pin(raw), 'size': len(raw), 'url': base + name} for name, raw in files.items()}}
    files['release-index.json'] = encoded(index)
    require(all(0 < len(raw) <= MAX_ASSET for raw in files.values()), 'Release asset exceeds size bound')
    require(verify_package(admitted.package, admitted.package_sha256,
                           admitted.keyring, admitted.fingerprint) == signed, 'Signed package changed')
    value = {'format': 1, 'version': version, 'sourceCommit': signed['sourceCommit'],
             'packageSha256': admitted.package_sha256,
             'releaseNotesSha256': admitted.summary['releaseNotesSha256'],
             'files': {name: {'sha256': pin(raw), 'size': len(raw)} for name, raw in files.items()}}
    return value, files


def verify_assets(admitted, handoff, directory, manifest_sha256):
    directory = Path(directory)
    require(directory.is_dir() and not directory.is_symlink(), 'Expected ordinary assets directory')
    value = decode(pinned(directory / 'manifest.json', manifest_sha256))
    expected, files = material(admitted, handoff)
    require(value == expected, 'Prepared assets differ from admitted release')
    require({path.name for path in directory.iterdir()} == set(files) | {'manifest.json'},
            'Unexpected asset inventory')
    for name, raw in files.items():
        require(read(directory / name, MAX_ASSET) == raw, 'Prepared asset changed: ' + name)
    return value


def prepare_assets(admitted, handoff, output):
    output = Path(output).absolute()
    for source in (*admitted.input_paths, Path(handoff)):
        require(not output.resolve().is_relative_to(Path(source).resolve())
                and not Path(source).resolve().is_relative_to(output.resolve()), 'Assets must be separate from inputs')
    value, files = material(admitted, handoff)
    manifest_pin = pin(encoded(value))
    if output.exists() or output.is_symlink():
        verify_assets(admitted, handoff, output, manifest_pin)
        return manifest_pin
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.release-assets-', dir=output.parent) as temporary:
        staging = Path(temporary) / 'assets'
        staging.mkdir()
        for name, raw in files.items():
            (staging / name).write_bytes(raw)
        (staging / 'manifest.json').write_bytes(encoded(value))
        verify_assets(admitted, handoff, staging, manifest_pin)
        require(not output.exists() and not output.is_symlink(), 'Assets output appeared during preparation')
        staging.rename(output)
    return manifest_pin

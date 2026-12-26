"""Explicitly prepare pinned Javadoc and provenance; offline verification never downloads."""
import argparse
from io import BytesIO
import json
from pathlib import Path, PurePosixPath
import stat
from urllib.request import urlopen
from zipfile import ZipFile, ZIP_DEFLATED, ZIP_STORED

import catalogue
from catalogue import require, keys, digest, decode, read, sha, MAX_BYTES, MAX_JSON_BYTES


def selected(record):
    return {f'zooglass-embedded-{record["version"]}-javadoc.jar':
            record['artifacts'][f'zooglass-embedded-{record["version"]}-javadoc.jar'],
            **{name: record['artifacts'][name] for name in catalogue.browser_names(record['version'])},
            **{'evidence/' + name: pin for name, pin in record['evidence'].items()}}


def safe_relative(name):
    return (isinstance(name, str) and bool(name) and not name.startswith('/')
            and not any(character in name for character in ('\\', ':', '\x00'))
            and all(part not in ('', '.', '..') for part in name.split('/')))


def local_input(root, relative):
    require(safe_relative(relative), 'Unsafe input path')
    root = Path(root)
    require(root.is_dir() and not root.is_symlink(), 'Expected a regular input directory')
    path = root
    for part in relative.split('/'):
        path = path / part
        require(not path.is_symlink(), 'Symlink input path is not allowed')
    return path


def validate_javadoc(raw):
    require(len(raw) <= MAX_BYTES, 'Javadoc exceeds compressed size bound')
    with ZipFile(BytesIO(raw)) as archive:
        entries = archive.infolist()
        require(0 < len(entries) <= 10000, 'Javadoc entry count exceeds bound')
        seen, files = set(), set()
        total = 0
        for entry in entries:
            name = entry.filename[:-1] if entry.is_dir() else entry.filename
            require(safe_relative(name) and entry.orig_filename == entry.filename, 'Unsafe Javadoc entry path')
            require(name not in seen, 'Duplicate Javadoc entry')
            mode = stat.S_IFMT(entry.external_attr >> 16)
            require(mode in (0, stat.S_IFREG, stat.S_IFDIR)
                    and (mode != stat.S_IFDIR or entry.is_dir()), 'Special Javadoc entry is not allowed')
            require(not entry.flag_bits & 1 and entry.compress_type in (ZIP_STORED, ZIP_DEFLATED),
                    'Unsupported Javadoc entry encoding')
            total += entry.file_size
            require(total <= MAX_BYTES, 'Javadoc expanded size exceeds bound')
            seen.add(name)
            if not entry.is_dir(): files.add(name)
        require('index.html' in files, 'Javadoc index is missing')
        for name in seen:
            require(not any(str(parent) in files for parent in PurePosixPath(name).parents),
                    'Javadoc file/directory collision')
        # Reading validates CRC and the declared sizes without extracting or
        # changing the original archive. The aggregate bound was checked first.
        for entry in entries:
            with archive.open(entry) as stream:
                require(len(stream.read(entry.file_size + 1)) == entry.file_size, 'Javadoc entry size mismatch')


def check_hashes(value, context):
    require(isinstance(value, dict) and bool(value)
            and all(safe_relative(name) and sha(pin) for name, pin in value.items()), 'Invalid ' + context)


def check_evidence(record, blobs):
    candidate = decode(blobs['evidence/candidate.json'])
    keys(candidate, ('format', 'coordinates', 'dependencies', 'inputs', 'payload', 'qualification', 'source', 'tools'),
         'candidate evidence')
    require(type(candidate['format']) is int and candidate['format'] == 1, 'Unknown candidate format')
    expected = {name: record['artifacts'][name]['sha256'] for name in catalogue.embedded_names(record['version'])}
    require(candidate['coordinates'] == record['coordinates'] and candidate['payload'] == expected,
            'Candidate coordinates or payload differ from edition')
    source = candidate['source']
    keys(source, ('commit', 'tree', 'files'), 'candidate source')
    require(source['commit'] == record['sourceCommit'] and catalogue.matches(source['tree'], r'[0-9a-f]{40}'),
            'Candidate source differs from edition')
    check_hashes(source['files'], 'source inventory')
    check_hashes(candidate['dependencies'], 'dependency inventory')
    keys(candidate['inputs'], ('runtime.jar', 'service.jar'), 'candidate input inventory')
    require(all(sha(value) for value in candidate['inputs'].values()), 'Invalid candidate input pin')
    candidate_pin = digest(blobs['evidence/candidate.json'])
    if record['status'] == 'published':
        report = decode(blobs['evidence/public-consumer-report.json'])
        keys(report, ('format', 'status', 'phase', 'repository', 'deploymentId', 'bundleSha256',
                      'candidateManifestSha256', 'payload', 'consumerChecks', 'localFixture',
                      'dependencies', 'preparationSha256'), 'public consumer evidence')
        require(type(report['format']) is int and report['format'] == 1
                and report['status'] == 'passed' and report['phase'] == 'published'
                and report['repository'] == catalogue.MAVEN and report['deploymentId'] is None
                and report['localFixture'] is False and type(report['consumerChecks']) is int
                and report['consumerChecks'] > 0, 'Incomplete public consumer evidence')
        require(report['candidateManifestSha256'] == candidate_pin and report['payload'] == expected
                and report['dependencies'] == candidate['dependencies']
                and sha(report['bundleSha256']) and sha(report['preparationSha256']),
                'Public consumer provenance chain differs from edition')
    else:
        combined = decode(blobs['evidence/combined.json'])
        keys(combined, ('format', 'version', 'tag', 'status', 'source', 'tools', 'service', 'embeddedPayload',
                        'embeddedManifestSha256', 'secondEmbeddedManifestSha256', 'runtimeSha256'), 'combined evidence')
        service = 'zooglass-' + record['version'] + '.jar'
        require(type(combined['format']) is int and combined['format'] == 1
                and combined['version'] == record['version'] and combined['tag'] == 'v' + record['version']
                and combined['status'] == 'unsigned-unqualified', 'Invalid combined candidate identity')
        require(combined['embeddedManifestSha256'] == candidate_pin
                and combined['secondEmbeddedManifestSha256'] == candidate_pin
                and combined['embeddedPayload'] == expected and combined['source'] == source
                and combined['service'] == {'file': service, 'sha256': record['artifacts'][service]['sha256']}
                and combined['service']['sha256'] == candidate['inputs']['service.jar']
                and combined['runtimeSha256'] == candidate['inputs']['runtime.jar'],
                'Combined candidate provenance chain differs from edition')


def validate_blobs(record, blobs):
    require(set(blobs) == set(selected(record)), 'Unexpected prepared input inventory')
    for name, pin in selected(record).items():
        require(digest(blobs[name]) == pin['sha256'], 'Prepared input hash mismatch: ' + name)
    validate_javadoc(blobs[f'zooglass-embedded-{record["version"]}-javadoc.jar'])
    check_evidence(record, blobs)


def prepare(record, output, cache=None, candidate=None, browser=None):
    catalogue.check_record(record)
    published = record['status'] == 'published'
    require((candidate is None) if published else (candidate is not None and cache is None),
            'Use explicit candidate inputs only for candidate editions')
    output = Path(output).absolute()
    downloads = catalogue.browser_names(record['version'])
    require(bool(downloads) == (browser is not None), 'Supply a browser transfer only for browser editions')
    for source in (cache, candidate, browser):
        if source is not None:
            source = Path(source).resolve()
            require(not output.resolve().is_relative_to(source) and not source.is_relative_to(output.resolve()),
                    'Preparation output must be separate from inputs')
    require(not output.exists() and not output.is_symlink(), 'Preparation output already exists')
    blobs = {}
    for name, pin in selected(record).items():
        limit = MAX_JSON_BYTES if name.startswith('evidence/') else MAX_BYTES
        if name in downloads:
            raw = read(local_input(browser, pin['path'].removeprefix('browser/')), limit)
        elif candidate is not None:
            raw = read(local_input(candidate, pin['path']), limit)
        elif cache is not None:
            raw = read(local_input(cache, name.rsplit('/', 1)[-1]), limit)
        else:
            with urlopen(pin['url'], timeout=60) as response:
                require(response.geturl().startswith('https://'), 'Download must remain HTTPS')
                raw = response.read(limit + 1)
            require(len(raw) <= limit, 'Downloaded input exceeds size bound')
        blobs[name] = raw
    validate_blobs(record, blobs)
    output.mkdir(parents=True, exist_ok=False)
    for name, raw in blobs.items():
        path = output / name
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open('xb') as stream: stream.write(raw)
    manifest = {'format': 1, 'edition': catalogue.release_identity(record), 'files': {name: digest(raw) for name, raw in blobs.items()}}
    with (output / 'manifest.json').open('x') as stream:
        stream.write(json.dumps(manifest, indent=2, sort_keys=True) + '\n')
    return verify(output, record)


def verify(prepared, record):
    catalogue.check_record(record)
    root = Path(prepared)
    require(root.is_dir() and not root.is_symlink(), 'Invalid prepared directory')
    expected = set(selected(record)) | {'manifest.json'}
    observed = set()
    for path in root.rglob('*'):
        require(not path.is_symlink(), 'Prepared symlink is not allowed')
        if path.is_dir():
            require(path.relative_to(root).as_posix() == 'evidence', 'Unexpected prepared directory')
        else:
            observed.add(path.relative_to(root).as_posix())
    require(observed == expected, 'Unexpected prepared file inventory')
    manifest = decode(read(root / 'manifest.json', MAX_JSON_BYTES))
    keys(manifest, ('format', 'edition', 'files'), 'preparation manifest')
    require(type(manifest['format']) is int and manifest['format'] == 1 and manifest['edition'] == catalogue.release_identity(record),
            'Preparation edition mismatch')
    blobs = {name: read(root / name, MAX_JSON_BYTES if name.startswith('evidence/') else MAX_BYTES)
             for name in selected(record)}
    require(manifest['files'] == {name: digest(raw) for name, raw in blobs.items()}, 'Preparation inventory mismatch')
    validate_blobs(record, blobs)
    return manifest


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--catalogue', type=Path, default=Path(__file__).with_name('catalogue.json'))
    parser.add_argument('--version', required=True)
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--cache', type=Path)
    parser.add_argument('--candidate', type=Path)
    parser.add_argument('--browser', type=Path, help='Verified browser transfer containing downloads/')
    args = parser.parse_args()
    prepare(catalogue.edition(catalogue.load(args.catalogue), args.version), args.output, args.cache, args.candidate, args.browser)
    print('Prepared pinned documentation inputs; edition remains incomplete')

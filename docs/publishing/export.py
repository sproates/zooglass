"""Export an explicit preview edition from pinned Git objects and prepared Javadoc."""
import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import subprocess
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED

import catalogue
import prepare

ROOT = Path(__file__).resolve().parents[2]
PLAN_FIELDS = {'format', 'version', 'guideSourceCommit', 'documentationRevision',
               'retrospective', 'status', 'topics', 'assets'}
TOPIC_FIELDS = {'id', 'profile', 'title', 'source'}
MAX_BYTES = 64 * 1024 * 1024


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def safe_path(value):
    if (not isinstance(value, str) or not re.fullmatch(r'[A-Za-z0-9_.\-/]+', value)
            or str(PurePosixPath(value)) != value or PurePosixPath(value).is_absolute()
            or any(part in ('.', '..') for part in value.split('/'))):
        raise ValueError('Expected a canonical relative content path')
    return value


def check_plan(plan, record):
    if (not isinstance(plan, dict) or set(plan) != PLAN_FIELDS
            or type(plan['format']) is not int or plan['format'] != 1
            or plan['version'] != record['version'] or plan['status'] != 'preview'
            or not isinstance(plan['guideSourceCommit'], str)
            or not re.fullmatch('[0-9a-f]{40}', plan['guideSourceCommit'])
            or type(plan['documentationRevision']) is not int or plan['documentationRevision'] < 1
            or type(plan['retrospective']) is not bool
            or (plan['guideSourceCommit'] != record['sourceCommit'] and not plan['retrospective'])
            or not isinstance(plan['topics'], list) or not 1 <= len(plan['topics']) <= 200
            or not isinstance(plan['assets'], list) or len(plan['assets']) > 200):
        raise ValueError('Invalid preview export plan or guide provenance')
    seen = set()
    for topic in plan['topics']:
        if (not isinstance(topic, dict) or set(topic) != TOPIC_FIELDS
                or topic['profile'] not in record['profiles']
                or not isinstance(topic['id'], str) or not re.fullmatch('[a-z][a-z0-9-]*', topic['id'])
                or not isinstance(topic['title'], str) or not 1 <= len(topic['title']) <= 120
                or any(ord(c) < 32 for c in topic['title'])
                or not safe_path(topic['source']).endswith('.md')):
            raise ValueError('Invalid topic or unavailable profile')
        key = (topic['profile'], topic['id'])
        if key in seen:
            raise ValueError('Duplicate topic within a profile')
        seen.add(key)
    client = ('service', 'browser-client')
    if (client in seen) != bool(catalogue.browser_names(record['version'])):
        raise ValueError('Browser chapter must match the release inventory')
    sources = {t['source'] for t in plan['topics']}
    for source in plan['assets']:
        safe_path(source)
        if source in sources:
            raise ValueError('Duplicate content asset')
        sources.add(source)
    return sorted(sources)


def git_file(repository, commit, path):
    """Read the named blob, never a mutable checkout file or a followed symlink."""
    selected = subprocess.check_output(
        ['git', '--literal-pathspecs', '-C', str(repository), 'ls-tree', '-z', commit, '--', path], timeout=15)
    if not selected.startswith(b'100644 blob ') or selected.count(b'\0') != 1:
        raise ValueError('Export input must be one ordinary committed file: ' + path)
    return subprocess.check_output(['git', '-C', str(repository), 'show', commit + ':' + path], timeout=15)


def edition_file(repository, plan, path):
    raw = git_file(repository, plan['guideSourceCommit'], path)
    if path.endswith('.md') and catalogue.browser_names(plan['version']):
        return raw.replace(b'{{version}}', plan['version'].encode('ascii'))
    return raw


def write_zip(path, files):
    with ZipFile(path, 'x', compression=ZIP_DEFLATED, compresslevel=9) as archive:
        for name, raw in sorted(files.items()):
            entry = ZipInfo(name, (1980, 1, 1, 0, 0, 0))
            entry.compress_type = ZIP_DEFLATED
            entry.create_system = 3
            entry.external_attr = 0o100644 << 16
            archive.writestr(entry, raw)


def export(record, plan, prepared, output, repository=ROOT):
    sources = check_plan(plan, record)
    prepared, output = Path(prepared).resolve(), Path(output).resolve()
    if prepared.is_relative_to(output) or output.is_relative_to(prepared):
        raise ValueError("Export output must be separate from prepared inputs")
    prepare.verify(prepared, record)
    content = {'content/' + path: edition_file(repository, plan, path) for path in sources}
    javadoc_name = f"zooglass-embedded-{record['version']}-javadoc.jar"
    content['api/javadoc.jar'] = (prepared / javadoc_name).read_bytes()
    if sum(map(len, content.values())) > MAX_BYTES:
        raise ValueError('Documentation export exceeds its size bound')
    manifest = {'format': 1, 'release': catalogue.release_identity(record), 'plan': plan,
                'javadocTransform': 'none', 'files': {name: digest(raw) for name, raw in sorted(content.items())}}
    content['manifest.json'] = (json.dumps(manifest, sort_keys=True, indent=2) + '\n').encode()
    # Recheck prepared bytes after reading: never export a changed API artifact.
    prepare.verify(prepared, record)
    if digest(content['api/javadoc.jar']) != record['artifacts'][javadoc_name]['sha256']:
        raise ValueError('Javadoc changed while exporting')
    output.mkdir(parents=True, exist_ok=False)
    path = output / 'content.zip'
    write_zip(path, content)
    pin = digest(path.read_bytes())
    verify_bundle(path, pin, record)
    (output / 'manifest.json').write_bytes(content['manifest.json'])
    (output / 'SHA256SUMS').write_text(pin + '  content.zip\n')
    return pin


def verify_bundle(path, pin, record):
    if not isinstance(pin, str) or not re.fullmatch('[0-9a-f]{64}', pin):
        raise ValueError('Expected an independently retained bundle SHA-256')
    path = Path(path)
    if path.stat().st_size > MAX_BYTES or digest(path.read_bytes()) != pin:
        raise ValueError('Documentation bundle differs from its retained pin')
    with ZipFile(path) as archive:
        entries = archive.infolist()
        names = [entry.filename for entry in entries]
        if (len(names) != len(set(names)) or len(names) > 402
                or sum(e.file_size for e in entries) > MAX_BYTES):
            raise ValueError('Duplicate or oversized documentation bundle')
        for entry in entries:
            safe_path(entry.filename)
            if entry.external_attr >> 16 != 0o100644:
                raise ValueError('Documentation bundles contain ordinary files only')
        manifest = catalogue.decode(archive.read('manifest.json'))
        if (not isinstance(manifest, dict) or set(manifest) != {'format', 'release', 'plan', 'javadocTransform', 'files'}
                or type(manifest['format']) is not int or manifest['format'] != 1
                or manifest['release'] != catalogue.release_identity(record) or manifest['javadocTransform'] != 'none'):
            raise ValueError('Mismatched documentation bundle provenance')
        sources = check_plan(manifest['plan'], record)
        expected = {'content/' + p for p in sources} | {'api/javadoc.jar'}
        if set(manifest['files']) != expected or set(names) != expected | {'manifest.json'}:
            raise ValueError('Missing or unexpected documentation content')
        if any(digest(archive.read(name)) != pin for name, pin in manifest['files'].items()):
            raise ValueError('Documentation content differs from its inventory')
        javadoc_name = f"zooglass-embedded-{record['version']}-javadoc.jar"
        if manifest['files']['api/javadoc.jar'] != record['artifacts'][javadoc_name]['sha256']:
            raise ValueError('Original Javadoc artifact differs')
    return manifest


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--catalogue', type=Path, default=Path(__file__).with_name('catalogue.json'))
    parser.add_argument('--plan', type=Path, required=True)
    parser.add_argument('--prepared', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    plan = catalogue.decode(args.plan.read_bytes())
    record = catalogue.edition(catalogue.load(args.catalogue), plan['version'])
    print('Preview content bundle SHA-256: ' + export(record, plan, args.prepared, args.output))

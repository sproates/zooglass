"""Preserve upstream notice bytes and inventory the exact executable dependencies."""
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path, PurePosixPath
import re
import stat
from zipfile import ZipFile

SUPPLEMENTS = Path(__file__).resolve().parent / 'notices'


def digest_bytes(data):
    return sha256(data).hexdigest()


def json_bytes(value):
    return (json.dumps(value, indent=2, sort_keys=True) + '\n').encode()


def checked_entries(archive):
    entries = archive.infolist()
    if len(entries) > 30000 or sum(e.file_size for e in entries) > 300_000_000:
        raise ValueError('Archive exceeds distribution bounds')
    seen, files, spellings = set(), set(), {}
    for entry in entries:
        name = entry.filename[:-1] if entry.is_dir() else entry.filename
        parts = name.split('/')
        if (not name or name.startswith('/') or '\\' in name or ':' in name
                or any(p in ('', '.', '..') for p in parts)
                or name.casefold() in seen or stat.S_ISLNK(entry.external_attr >> 16)):
            raise ValueError('Unsafe, duplicate or case-colliding archive path')
        seen.add(name.casefold())
        if not entry.is_dir():
            files.add(name.casefold())
        for size in range(1, len(parts) + 1):
            prefix = '/'.join(parts[:size])
            previous = spellings.setdefault(prefix.casefold(), prefix)
            if previous != prefix:
                raise ValueError('Case-colliding archive directory')
    for name in seen:
        if any(str(parent) in files for parent in PurePosixPath(name).parents):
            raise ValueError('Archive file conflicts with directory')
    return [e for e in entries if not e.is_dir()]


def notice_paths(archive):
    return [e.filename for e in checked_entries(archive)
            if re.search(r'(?i)(?:^|[-_.])(license|licence|notice|copying|copyright)(?:$|[-_.])',
                         PurePosixPath(e.filename).name)]


def supplement_files(record):
    result = {}
    for name, expected in record['files'].items():
        if name.startswith('/') or '..' in PurePosixPath(name).parts or '\\' in name:
            raise ValueError('Unsafe supplement path')
        path = SUPPLEMENTS / name
        if path.is_symlink() or digest_bytes(path.read_bytes()) != expected:
            raise ValueError('Changed notice supplement')
        result[name] = path.read_bytes()
    return result


def inventory(service):
    supplements = json.loads((SUPPLEMENTS / 'supplements.json').read_text())
    entries, components, unresolved = {}, [], []
    used = set()
    with ZipFile(service) as jar:
        names = [e.filename for e in checked_entries(jar)]
        loader = supplements['loader']
        classes = {n: digest_bytes(jar.read(n)) for n in sorted(names)
                   if n.startswith('org/springframework/boot/loader/')}
        identity = digest_bytes(json.dumps(classes, sort_keys=True, separators=(',', ':')).encode())
        if not classes or identity != loader['classesSha256']:
            raise ValueError('Loader differs from reviewed notice supplement')
        loader_entries = {}
        for name, data in supplement_files(loader).items():
            target = 'third-party/' + name
            entries[target] = data
            loader_entries[target] = digest_bytes(data)
        components.append({'component': 'spring-boot-loader-' + loader['version'],
                           'classesSha256': identity, 'provenance': loader, 'notices': loader_entries})
        for name in sorted(n for n in names if n.startswith('BOOT-INF/lib/') and n.endswith('.jar')):
            filename = PurePosixPath(name).name
            data = jar.read(name)
            digest = digest_bytes(data)
            extracted = {}
            with ZipFile(BytesIO(data)) as dependency:
                for path in notice_paths(dependency):
                    if dependency.getinfo(path).file_size > 2_000_000:
                        raise ValueError('Notice exceeds distribution bounds')
                    target = 'third-party/' + filename + '/' + path
                    text = dependency.read(path)
                    entries[target] = text
                    extracted[target] = digest_bytes(text)
            supplemental = supplements['dependencies'].get(filename)
            if supplemental:
                used.add(filename)
                if digest != supplemental['artifactSha256']:
                    raise ValueError('Dependency differs from reviewed notice supplement')
                for path, text in supplement_files(supplemental).items():
                    target = 'third-party/' + filename + '/supplemental/' + PurePosixPath(path).name
                    if target in entries:
                        raise ValueError('Duplicate supplemental notice')
                    entries[target] = text
                    extracted[target] = digest_bytes(text)
            if not extracted:
                unresolved.append(filename)
            components.append({'component': filename, 'sha256': digest, 'notices': extracted,
                               'supplement': supplemental,
                               'status': 'texts-preserved' if extracted else 'release-review-required'})
    if used != set(supplements['dependencies']):
        raise ValueError('Unused dependency notice supplement; update reviewed inventory')
    if len(components) == 1:
        raise ValueError('No packaged service dependencies')
    report = {'format': 1, 'components': components, 'unresolved': unresolved,
              'scope': 'Upstream text preservation and provenance, not a legal compliance determination'}
    entries['third-party/inventory.json'] = json_bytes(report)
    entries['third-party/README.md'] = (
        '# Third-party material\n\nThe executable retains its upstream dependency JARs unchanged. This directory\n'
        'also preserves their detected licence and notice texts byte-for-byte. The\n'
        'inventory records each JAR hash, extracted paths and pinned supplements.\n'
        'Text presence alone is not a legal compliance determination.\n\n'
        'Missing texts requiring release review: ' + (', '.join(unresolved) or 'none detected') + '.\n').encode()
    return entries, report

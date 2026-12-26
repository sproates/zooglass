"""Strict catalogue for pinned documentation inputs; no completed editions yet."""
from copy import deepcopy
from datetime import datetime
import hashlib
import json
from pathlib import Path
import re
import stat

MAX_BYTES = 64 * 1024 * 1024
MAX_JSON_BYTES = 4 * 1024 * 1024
MAVEN = 'https://repo.maven.apache.org/maven2'
RELEASES = 'https://github.com/sproates/zooglass/releases/download'


def require(condition, message):
    if not condition:
        raise ValueError(message)


def keys(value, expected, context):
    require(isinstance(value, dict) and set(value) == set(expected), 'Invalid ' + context + ' fields')


def matches(value, pattern):
    return isinstance(value, str) and re.fullmatch(pattern, value) is not None


def sha(value):
    return matches(value, r'[0-9a-f]{64}')


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def read(path, limit=MAX_BYTES):
    path = Path(path)
    require(stat.S_ISREG(path.lstat().st_mode), 'Expected a regular input file')
    require(path.stat().st_size <= limit, 'Input exceeds size bound')
    with path.open('rb') as stream:
        raw = stream.read(limit + 1)
    require(len(raw) <= limit, 'Input exceeds size bound')
    return raw


def decode(raw):
    require(len(raw) <= MAX_JSON_BYTES, 'JSON exceeds size bound')
    def unique(pairs):
        result = {}
        for key, value in pairs:
            require(key not in result, 'Duplicate JSON key')
            result[key] = value
        return result
    return json.loads(raw, object_pairs_hook=unique,
                      parse_constant=lambda _: (_ for _ in ()).throw(ValueError('Invalid JSON number')))


def embedded_names(version):
    base = 'zooglass-embedded-' + version
    return {base + suffix for suffix in ('.jar', '.pom', '-sources.jar', '-javadoc.jar')}


def browser_names(version):
    if tuple(map(int, version.split('.'))) < (0, 1, 5):
        return set()
    return {f'zooglass-browser-{version}.{extension}' for extension in ('tgz', 'zip')}


def check_record(record):
    keys(record, ('version', 'status', 'profiles', 'tag', 'publishedAt', 'sourceCommit',
                  'coordinates', 'artifacts', 'evidence', 'documentation'), 'edition')
    version = record['version']
    require(matches(version, r'(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)'), 'Invalid stable version')
    require(record['status'] in ('published', 'candidate'), 'Invalid publication status')
    require(matches(record['sourceCommit'], r'[0-9a-f]{40}'), 'Invalid source commit')
    require(record['coordinates'] == {'groupId': 'io.zooglass', 'artifactId': 'zooglass-embedded',
                                      'version': version}, 'Mismatched Maven coordinates')
    # Completion needs separately audited manuals and deployment evidence, not an
    # input preparation or export. That schema belongs to the later delivery.
    require(record['documentation'] == {'status': 'unprepared'}, 'Unsupported documentation completion claim')
    names = embedded_names(version)
    published = record['status'] == 'published'
    if published:
        require(version in ('0.1.0', '0.1.1', '0.1.2', '0.1.3'),
                'Published catalogue currently admits only historical versions 0.1.0–0.1.3')
        require(record['profiles'] == ['embedded'], 'Published catalogue currently admits embedded-only releases')
        require(record['tag'] == 'embedded-v' + version, 'Mismatched published release tag')
        date = record['publishedAt']
        require(matches(date, r'\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z'), 'Invalid publication date')
        datetime.strptime(date, '%Y-%m-%dT%H:%M:%SZ')
        expected_evidence = {'candidate.json', 'public-consumer-report.json'}
    else:
        require(tuple(int(part) for part in version.split('.')) >= (0, 1, 4),
                'Combined candidates start at version 0.1.4')
        require(record['profiles'] == ['service', 'embedded'], 'Candidate requires both release profiles')
        require(record['tag'] is None and record['publishedAt'] is None, 'Candidate is not published')
        names |= {'zooglass-' + version + '.jar'} | browser_names(version)
        expected_evidence = {'candidate.json', 'combined.json'}
    keys(record['artifacts'], names, 'artifact inventory')
    keys(record['evidence'], expected_evidence, 'evidence inventory')
    for group in ('artifacts', 'evidence'):
        for name, pin in record[group].items():
            keys(pin, ('url' if published else 'path', 'sha256'), 'input pin')
            require(sha(pin['sha256']), 'Invalid input SHA-256')
            if published:
                expected = (f'{MAVEN}/io/zooglass/zooglass-embedded/{version}/{name}' if group == 'artifacts'
                            else f'{RELEASES}/{record["tag"]}/{name}')
                require(pin['url'] == expected, 'Unexpected published input URL')
            else:
                expected = ({'candidate.json': 'first/manifest.json', 'combined.json': 'combined/manifest.json'}[name]
                            if group == 'evidence' else ('first/payload/' if name in embedded_names(version)
                                                        else 'browser/downloads/' if name in browser_names(version)
                                                        else 'combined/') + name)
                require(pin['path'] == expected, 'Unexpected candidate input path')
    return record


def release_identity(record):
    """Copy only product identity, excluding documentation's own completion/hash metadata.

    Callers still validate the complete catalogue record at their entry point.
    This projection does not admit an edition or authorise its promotion.
    """
    fields = ('version', 'status', 'profiles', 'tag', 'publishedAt', 'sourceCommit',
              'coordinates', 'artifacts', 'evidence')
    return deepcopy({field: record[field] for field in fields})


def validate(catalogue):
    keys(catalogue, ('format', 'latestComplete', 'editions'), 'catalogue')
    require(type(catalogue['format']) is int and catalogue['format'] == 1, 'Unknown catalogue format')
    require(catalogue['latestComplete'] is None, 'No documentation edition is complete; latest must remain null')
    records = catalogue['editions']
    require(isinstance(records, list) and 0 < len(records) <= 1000, 'Invalid edition inventory')
    versions = [check_record(record)['version'] for record in records]
    require(len(set(versions)) == len(versions), 'Duplicate edition version')
    return catalogue


def load(path):
    return validate(decode(read(path, MAX_JSON_BYTES)))


def edition(catalogue, version):
    validate(catalogue)
    found = [record for record in catalogue['editions'] if record['version'] == version]
    require(len(found) == 1, 'Unknown documentation edition')
    return found[0]

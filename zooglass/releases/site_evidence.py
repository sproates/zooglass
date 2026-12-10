"""Verify a retained whole-site artifact and its actual public HTTPS bytes."""
from hashlib import sha256, file_digest
import http.client
from pathlib import Path, PurePosixPath
import re
import time
import stat
from urllib.parse import quote

from admission import decode, pinned, read, require
from activation import validate_activation_record
from release_assets import encoded

BASE = 'https://zooglass.io/'
MAX_FILE = 128 * 1024 * 1024
MANIFEST = 'site-deployment.json'


def activation_value(path, pin):
    value = decode(pinned(Path(path), pin))
    return validate_activation_record(value)


def verify_site(directory, manifest_pin, activation, activation_pin, stage):
    directory = Path(directory)
    value = activation_value(activation, activation_pin)
    raw = pinned(directory / MANIFEST, manifest_pin)
    site = decode(raw)
    require(set(site) == {'format', 'baseUrl', 'rendererCommit', 'activationSha256', 'stage', 'latestComplete', 'files'}
            and type(site['format']) is int and site['format'] == 1, 'Invalid site manifest')
    latest = value['previous']['websiteLatest'] if stage == 'numbered' else value['version']
    require(stage in ('numbered', 'latest') and site['stage'] == stage
            and site['baseUrl'] == BASE and site['rendererCommit'] == value['website']['rendererCommit']
            and site['activationSha256'] == activation_pin and site['latestComplete'] == latest,
            'Site is not the expected activation and stage')
    files = site['files']
    require(isinstance(files, dict) and 1 <= len(files) <= 20000 and MANIFEST not in files,
            'Invalid whole-site inventory')
    for name, digest in files.items():
        require(isinstance(name, str) and re.fullmatch(r'[A-Za-z0-9_.$/@+\-]+(?:\.[A-Za-z0-9_.$/@+\-]+)*', name)
                and str(PurePosixPath(name)) == name and not name.startswith('/')
                and '..' not in PurePosixPath(name).parts, 'Unsafe site path')
        require(isinstance(digest, str) and re.fullmatch('[0-9a-f]{64}', digest), 'Invalid site hash')
        require((directory / name).stat().st_size <= MAX_FILE, 'Site file exceeds verification bound')
    require(stat.S_ISDIR(directory.lstat().st_mode), 'Expected ordinary site directory')
    entries, directories = {}, set()
    for path in directory.rglob('*'):
        mode = path.lstat().st_mode
        name = path.relative_to(directory).as_posix()
        require(stat.S_ISDIR(mode) or stat.S_ISREG(mode), 'Non-regular site entry')
        if stat.S_ISDIR(mode):
            directories.add(name)
        else:
            require(path.stat().st_size <= MAX_FILE, 'Site file exceeds verification bound')
            entries[name] = path
        require(len(entries) + len(directories) <= 30000, 'Site inventory exceeds bound')
    require(set(entries) == set(files) | {MANIFEST}, 'Whole-site file inventory differs')
    expected_directories = {str(parent) for name in files for parent in PurePosixPath(name).parents if str(parent) != '.'}
    require(directories == expected_directories, 'Unexpected site directory')
    actual = {}
    for name in files:
        with entries[name].open('rb') as stream:
            actual[name] = file_digest(stream, 'sha256').hexdigest()
    require(actual == files, 'Whole-site files differ from the retained manifest')
    docs = decode(read(directory / 'documentation-deployment.json'))
    require(docs.get('format') == 2 and docs.get('preview') is False
            and docs.get('activationSha256') == activation_pin and docs.get('stage') == stage
            and docs.get('latestComplete') == latest
            and docs.get('rendererCommit') == site['rendererCommit'], 'Documentation deployment state differs')
    expected = {item['version']: {'bundleSha256': item['sha256'], 'originalJavadocSha256': item['javadocSha256']}
                for item in value['documentation']['editions']}
    require(docs.get('editions') == expected, 'Retained editions differ from activation')
    for version, entry in expected.items():
        name = 'documentation/' + version + '/original-javadoc.jar'
        require(files.get(name) == entry['originalJavadocSha256'], 'Original public Javadoc differs')
    return site


def download(path):
    """Only the production origin, without redirects, proxy credentials or authentication."""
    connection = http.client.HTTPSConnection('zooglass.io', timeout=30)
    try:
        connection.request('GET', '/' + quote(path, safe='/._-~'), headers={'Cache-Control': 'no-cache'})
        response = connection.getresponse()
        require(response.status == 200, 'Public site HTTP status differs: ' + str(response.status))
        data = response.read(MAX_FILE + 1)
        require(len(data) <= MAX_FILE, 'Public site response exceeds bound')
        return data
    finally:
        connection.close()


def check_public(directory, manifest_pin, activation, activation_pin, stage, *, fetch=download):
    site = verify_site(directory, manifest_pin, activation, activation_pin, stage)
    deadline = time.monotonic() + 600
    require(sha256(fetch(MANIFEST)).hexdigest() == manifest_pin, 'Public site manifest differs')
    for name, digest in site['files'].items():
        require(time.monotonic() < deadline, 'Public site verification deadline exceeded')
        require(sha256(fetch(name)).hexdigest() == digest, 'Public site file differs: ' + name)
    require(sha256(fetch(MANIFEST)).hexdigest() == manifest_pin, 'Public site changed during verification')
    verify_site(directory, manifest_pin, activation, activation_pin, stage)
    return site


def report_identity(site, manifest_pin, activation_pin):
    return {'format': 1, 'status': 'passed', 'scope': 'public-documentation-site',
            'baseUrl': BASE, 'activationSha256': activation_pin, 'siteManifestSha256': manifest_pin,
            'rendererCommit': site['rendererCommit'], 'stage': site['stage'],
            'latestComplete': site['latestComplete'], 'files': site['files']}


def verify_public_site(directory, manifest_pin, activation, activation_pin, stage, output, *, fetch=download):
    site = verify_site(directory, manifest_pin, activation, activation_pin, stage)
    output = Path(output).absolute()
    for source in (Path(directory), Path(activation)):
        require(not output.resolve().is_relative_to(source.resolve())
                and not source.resolve().is_relative_to(output.resolve()), 'Public report overlaps retained inputs')
    require(not output.exists() and not output.is_symlink(), 'Use a new public report path')
    result = report_identity(site, manifest_pin, activation_pin)
    result['status'] = 'failed'
    try:
        check_public(directory, manifest_pin, activation, activation_pin, stage, fetch=fetch)
        result['status'] = 'passed'
    finally:
        output.parent.mkdir(parents=True, exist_ok=True)
        with output.open('xb') as stream:
            stream.write(encoded(result))
    return result


def verify_report(report, report_pin, directory, manifest_pin, activation, activation_pin, stage):
    site = verify_site(directory, manifest_pin, activation, activation_pin, stage)
    value = decode(pinned(Path(report), report_pin))
    require(value == report_identity(site, manifest_pin, activation_pin), 'Public site report is incomplete or belongs to another deployment')
    return value

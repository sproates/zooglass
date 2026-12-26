"""Join existing release evidence before Central staging; never authorise publication.

Verification deliberately needs the original clean core checkout, prepared harness
and runtime environment. Website verification executes the explicitly pinned clean
website checkout with this Python interpreter and its installed parser dependencies.
"""
from dataclasses import dataclass
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
from zipfile import ZipFile

import signed_package
from operational_inputs import ROOT, candidate_identity
from compatibility_manifest import check_pin, digest
from publisher_environment import PUBLISHER_TOKENS, child_environment

LIMIT = 4 * 1024 * 1024
PENDING = ['staged-consumer', 'github-draft', 'central-publication',
           'central-public-verification', 'github-publication', 'service-public-verification',
           'documentation-activation', 'documentation-public-verification',
           'website-latest', 'github-latest', 'closeout']


@dataclass(frozen=True)
class Admission:
    summary: dict
    package: Path
    package_sha256: str
    keyring: Path
    fingerprint: str
    embedded_manifest_sha256: str
    input_paths: tuple[Path, ...]
    browser_directory: Path | None = None


def require(condition, message):
    if not condition:
        raise ValueError(message)


def fields(value, names):
    require(isinstance(value, dict) and set(value) == set(names), 'Invalid admission fields')


def read(path, limit=LIMIT):
    require(stat.S_ISREG(path.lstat().st_mode) and path.stat().st_size <= limit,
            'Expected bounded regular admission input')
    with path.open('rb') as stream:
        raw = stream.read(limit + 1)
    require(len(raw) <= limit, 'Admission input exceeds size bound')
    return raw


def decode(raw):
    def unique(pairs):
        value = {}
        for key, item in pairs:
            require(key not in value, 'Duplicate admission JSON key')
            value[key] = item
        return value
    return json.loads(raw, object_pairs_hook=unique,
                      parse_constant=lambda _: (_ for _ in ()).throw(ValueError('Invalid JSON number')))


def pinned(path, pin):
    check_pin(pin)
    raw = read(path)
    require(sha256(raw).hexdigest() == pin, 'Admission input differs from pin')
    return raw


def clean_checkout(path, commit):
    require(isinstance(commit, str) and re.fullmatch('[0-9a-f]{40}', commit), 'Invalid checkout commit')
    def git(*args):
        return subprocess.check_output(['git', '-C', str(path), *args], text=True, timeout=30).strip()
    require(git('rev-parse', 'HEAD') == commit and not git('status', '--porcelain', '--untracked-files=normal'),
            'Admission requires the pinned clean checkout')


# Reuse the website's admission and rendered-output validator. No renderer copy,
# no build, and no code from a mutable/unpinned checkout is imported.
WEBSITE_CHECK = '''
import json, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from documentation.import_handoff import read_handoff, preview_config, verify_existing, website_identity
checkout, commit, handoff, pin, preview, receipt_pin = sys.argv[1:]
from documentation.bundles import digest
assert website_identity() == commit, 'Website checkout changed'
preview = Path(preview)
raw = (preview / 'preview-receipt.json').read_bytes()
assert digest(raw) == receipt_pin, 'Preview receipt pin differs'
receipt = json.loads(raw)
identity = {'format': 1, 'status': 'preview-verified', 'handoffSha256': pin,
            'websiteCommit': commit, 'base': receipt['base']}
config = preview_config(read_handoff(Path(handoff), pin))
verify_existing(preview, identity, config)
assert website_identity() == commit, 'Website checkout changed'
print(json.dumps({'status': 'preview-verified', 'websiteCommit': commit}))
'''


REPORT_CHECK = """
import json, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import operational, example_qualification, ha_qualification
candidate, prepared, prepared_pin = sys.argv[2:5]
reports = json.loads(sys.argv[5])
result = {}
for name, module in (('operational', operational), ('examples', example_qualification), ('ha', ha_qualification)):
    output, pin = reports[name]
    value = module.verify_report(Path(output), pin, Path(candidate), Path(prepared), prepared_pin)
    result[name] = value['inputs']
print(json.dumps(result))
"""


def verification_environment():
    # The publisher owns its credential. Offline validation and its Node child
    # must not inherit it; never mutate the credential-owning process environment.
    return child_environment()


def verify_reports(candidate, prepared, prepared_pin, reports):
    result = subprocess.run([sys.executable, '-I', '-c', REPORT_CHECK, str(Path(__file__).parent),
                             str(candidate), str(prepared), prepared_pin, json.dumps(reports)],
                            check=True, capture_output=True, text=True, timeout=300,
                            env=verification_environment())
    return decode(result.stdout)


def verify_website(checkout, commit, handoff, handoff_pin, preview, receipt_pin):
    clean_checkout(checkout, commit)
    pinned(preview / 'preview-receipt.json', receipt_pin)
    result = subprocess.run([sys.executable, '-I', '-c', WEBSITE_CHECK, str(checkout), commit,
                             str(handoff), handoff_pin, str(preview), receipt_pin],
                            check=True, capture_output=True, text=True, timeout=180,
                            env=verification_environment())
    require(decode(result.stdout) == {'status': 'preview-verified', 'websiteCommit': commit},
            'Unexpected website verification result')
    clean_checkout(checkout, commit)


def inspect_admission(request_path, request_sha256):
    # Keep publisher credentials out of *all* verification descendants, including
    # GPG and Git, while leaving the publisher process and its environment intact.
    if any(os.environ.get(token) for token in PUBLISHER_TOKENS):
        script = """
import json, sys
from dataclasses import asdict
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from admission import inspect_admission
print(json.dumps(asdict(inspect_admission(Path(sys.argv[2]), sys.argv[3])), default=str))
"""
        result = subprocess.run([sys.executable, '-I', '-c', script, str(Path(__file__).parent),
                                 str(Path(request_path).absolute()), request_sha256],
                                check=True, capture_output=True, text=True, timeout=600,
                                env=verification_environment())
        value = decode(result.stdout)
        fields(value, ('summary', 'package', 'package_sha256', 'keyring', 'fingerprint',
                       'embedded_manifest_sha256', 'input_paths', 'browser_directory'))
        return Admission(value['summary'], Path(value['package']), value['package_sha256'],
                         Path(value['keyring']), value['fingerprint'], value['embedded_manifest_sha256'],
                         tuple(Path(item) for item in value['input_paths']),
                         Path(value['browser_directory']) if value['browser_directory'] else None)
    return _inspect_admission(request_path, request_sha256)


def _inspect_admission(request_path, request_sha256):
    request_path = Path(request_path).absolute()
    request = decode(pinned(request_path, request_sha256))
    require(isinstance(request, dict) and type(request.get('format')) is int
            and request['format'] in (1, 2), 'Invalid admission format')
    required = {'format', 'package', 'candidate', 'prepared', 'reports',
                'documentation', 'releaseNotes', 'qualification'}
    fields(request, required | ({'browser'} if request['format'] == 2 else set()))
    paths = [request_path.resolve()]

    def path(value):
        require(isinstance(value, str) and value and not Path(value).is_absolute(),
                'Admission paths must be relative to the request')
        result = request_path.parent / value
        require(not result.is_symlink(), 'Symlink admission input')
        result = result.resolve(strict=True)
        paths.append(result)
        return result

    def reference(value):
        fields(value, ('path', 'sha256'))
        check_pin(value['sha256'])
        return path(value['path']), value['sha256']

    fields(request['package'], ('path', 'sha256', 'keyring', 'fingerprint'))
    p = request['package']
    package, keyring = path(p['path']), path(p['keyring'])
    require(isinstance(p['fingerprint'], str) and re.fullmatch('[0-9A-F]{40}', p['fingerprint']),
            'Invalid signing fingerprint')
    signed = signed_package.verify_package(package, p['sha256'], keyring, p['fingerprint'])
    require((request['format'] == 1) == (signed['version'] == '0.1.4'),
            'Only 0.1.4 uses the original admission format without browser evidence')
    candidate = path(request['candidate'])
    bound = candidate_identity(candidate)
    clean_checkout(ROOT, signed['sourceCommit'])
    combined_path = candidate / 'combined/manifest.json'
    require(read(combined_path) == read(package / 'combined-candidate.json'),
            'Signed package and operational candidate differ')
    combined = decode(read(combined_path))
    require(bound['version'] == signed['version'] and bound['sourceCommit'] == signed['sourceCommit'],
            'Signed package and report identity differ')
    require(bound['distributionFiles'] == {name: signed['files']['service/' + name]
                                          for name in signed_package.service_files(signed['version'])},
            'Signed and qualified service distributions differ')
    prepared, prepared_pin = reference(request['prepared'])
    fields(request['reports'], ('operational', 'examples', 'ha'))
    reports, report_paths = {}, {}
    for name in ('operational', 'examples', 'ha'):
        output, pin = reference(request['reports'][name])
        reports[name] = pin
        report_paths[name] = [str(output), pin]
    verified = verify_reports(candidate, prepared, prepared_pin, report_paths)
    require(verified == {name: bound for name in reports},
            'Qualification reports name different candidate inputs')

    browser_directory = browser = None
    if request['format'] == 2:
        from browser_admission import admit
        browser_directory, browser = admit(request['browser'], reference, bound, p['sha256'], p['fingerprint'])

    docs = request['documentation']
    fields(docs, ('handoff', 'website'))
    handoff, handoff_pin = reference(docs['handoff'])
    manifest = decode(pinned(handoff / 'handoff.json', handoff_pin))
    fields(docs['website'], ('checkout', 'commit', 'preview', 'receiptSha256'))
    website = docs['website']
    checkout, preview = path(website['checkout']), path(website['preview'])
    verify_website(checkout, website['commit'], handoff, handoff_pin, preview, website['receiptSha256'])
    entries = [entry for entry in manifest['editions'] if entry['version'] == signed['version']]
    require(len(entries) == 1, 'Documentation must contain this release exactly once')
    edition = entries[0]
    bundle_raw = read(handoff / edition['bundle'], 64 * 1024 * 1024)
    require(sha256(bundle_raw).hexdigest() == edition['sha256'],
            'Documentation bundle changed during admission')
    with ZipFile(BytesIO(bundle_raw)) as archive:
        content = decode(archive.read('manifest.json'))
    release = content['release']
    require(release['sourceCommit'] == signed['sourceCommit']
            and release['profiles'] == ['service', 'embedded'] and release['status'] == 'candidate',
            'Documentation product identity differs')
    expected = combined['embeddedPayload'] | {f"zooglass-{signed['version']}.jar": bound['serviceSha256']}
    if browser:
        expected.update({name: item['sha256'] for name, item in browser['files'].items()})
    require({name: item['sha256'] for name, item in release['artifacts'].items()} == expected,
            'Documentation artifacts differ from the signed package')
    require(release['evidence']['combined.json']['sha256'] == bound['combinedManifestSha256']
            and release['evidence']['candidate.json']['sha256'] == combined['embeddedManifestSha256'],
            'Documentation candidate provenance differs')

    notes, notes_pin = reference(request['releaseNotes'])
    notes_raw = pinned(notes, notes_pin)
    require(notes_raw == read(package / 'embedded/evidence/release-notes.md'),
            'Reviewed release notes differ from signed release notes')
    notes_text = notes_raw.decode('utf-8')
    require(re.search(r'^# [^\n]*\b' + re.escape(signed['version']) + r'(?![0-9.])[^\n]*$',
                      notes_text, re.MULTILINE), 'Release notes need a heading naming this version')
    qualification, qualification_pin = reference(request['qualification'])
    review = decode(pinned(qualification, qualification_pin))
    expected_review = {'format': 1, 'status': 'reviewed-for-staging', 'releaseReady': False,
                       'version': signed['version'], 'sourceCommit': signed['sourceCommit'],
                       'bundleSha256': edition['sha256'], 'guideSourceCommit': edition['guideSourceCommit'],
                       'documentationRevision': edition['documentationRevision'], 'releaseNotesSha256': notes_pin}
    fields(review, (*expected_review, 'readerQualification'))
    require(all(type(review[key]) is type(value) and review[key] == value for key, value in expected_review.items()),
            'Staging review does not match these release and guide inputs')
    reader, reader_pin = reference(review['readerQualification'])
    require(bool(pinned(reader, reader_pin).strip()), 'Reader qualification must not be empty')
    # Every reference uses the admission request directory, including this nested
    # attestation reference, so relocation has one explicit base.
    clean_checkout(ROOT, signed['sourceCommit'])
    pinned(request_path, request_sha256)
    require(signed_package.verify_package(package, p['sha256'], keyring, p['fingerprint']) == signed,
            'Signed package changed during admission')
    summary = {'format': 1, 'status': 'admitted-for-staging', 'releaseReady': False,
               'version': signed['version'], 'sourceCommit': signed['sourceCommit'],
               'packageSha256': p['sha256'], 'reports': reports,
               'documentation': {'handoffSha256': handoff_pin, 'bundleSha256': edition['sha256'],
                                 'websiteCommit': website['commit'], 'previewReceiptSha256': website['receiptSha256']},
               'releaseNotesSha256': notes_pin, 'qualificationSha256': qualification_pin,
               'pending': PENDING.copy()}
    if browser:
        require(admit(request['browser'], reference, bound, p['sha256'], p['fingerprint'])
                == (browser_directory, browser),
                'Browser evidence changed during admission')
        summary.update(format=2, browser=browser)
        summary['pending'].extend(['npm-publication', 'npm-public-verification', 'npm-latest'])
    return Admission(summary, package, p['sha256'], keyring, p['fingerprint'],
                     signed['embeddedManifestSha256'], tuple(dict.fromkeys(paths)), browser_directory)

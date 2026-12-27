"""Prepare a pinned documentation activation request from actual public release evidence.

This file authorises no deployment or latest update. The website validates its own
renderer commit and original handoff before producing a numbered deployment.
"""
from datetime import datetime
from io import BytesIO
from pathlib import Path
import re
from zipfile import ZipFile

from admission import ROOT, decode, fields, pinned, read, require
from compatibility_manifest import check_pin, digest
from coordinated_publication import context, handoff_path
from github_publication import durable_directory, write_new
from public_service import public_identity
from release_page import expected_body
from public_service_evidence import verify_report as verify_service_report
from release_assets import MAX_ASSET, encoded, pin, verify_assets
from remote_consumer import verify_remote_report

HISTORICAL = {'0.1.0', '0.1.1', '0.1.2', '0.1.3'}
EDITION_FIELDS = {'version', 'bundle', 'sha256', 'sourceCommit', 'guideSourceCommit',
                  'documentationRevision', 'javadocSha256', 'sourceReferences'}


def version_tuple(value):
    require(isinstance(value, str) and re.fullmatch(r'(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)', value),
            'Invalid activation version')
    return tuple(map(int, value.split('.')))


def check_previous(value, target, editions):
    fields(value, ('websiteLatest', 'githubLatest'))
    previous = value['websiteLatest']
    if previous is not None:
        require(previous in editions and version_tuple(previous) <= version_tuple(target),
                'Previous website latest is absent or newer than this activation')
    github = value['githubLatest']
    fields(github, ('id', 'tag'))
    require(type(github['id']) is int and 0 < github['id'] < 2**63, 'Invalid previous GitHub release ID')
    tag = github['tag']
    require(isinstance(tag, str) and 0 < len(tag) <= 200
            and all(ord(char) >= 32 and ord(char) != 127 for char in tag),
            'Invalid previous GitHub tag')


def publication_identity(value, version):
    fields(value, ('repository', 'releaseId', 'tag', 'publishedAt', 'centralReportSha256',
                   'serviceReportSha256', 'releaseIndexSha256'))
    require(value['repository'] == 'sproates/zooglass' and value['tag'] == 'v' + version
            and type(value['releaseId']) is int and 0 < value['releaseId'] < 2**63,
            'Invalid retained publication identity')
    require(isinstance(value['publishedAt'], str)
            and re.fullmatch(r'\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z', value['publishedAt']),
            'Invalid retained publication timestamp')
    datetime.strptime(value['publishedAt'], '%Y-%m-%dT%H:%M:%SZ')
    for name in ('centralReportSha256', 'serviceReportSha256', 'releaseIndexSha256'):
        check_pin(value[name])


def edition_identity(entry):
    fields(entry, EDITION_FIELDS)
    version_tuple(entry['version'])
    require(entry['bundle'] == f"editions/{entry['version']}/content.zip", 'Invalid retained edition path')
    for name in ('sourceCommit', 'guideSourceCommit'):
        require(isinstance(entry[name], str) and re.fullmatch('[0-9a-f]{40}', entry[name]),
                'Invalid retained edition source')
    for name in ('sha256', 'javadocSha256'):
        check_pin(entry[name])
    require(type(entry['documentationRevision']) is int and entry['documentationRevision'] > 0,
            'Invalid retained documentation revision')
    refs = entry['sourceReferences']
    require(isinstance(refs, list) and len(refs) <= 200 and all(isinstance(ref, str) and ref
            and len(ref) <= 512 and not ref.startswith('/') and '\\' not in ref
            and all(part not in ('', '.', '..') for part in ref.split('/'))
            and all(ord(char) >= 32 and ord(char) != 127 for char in ref) for ref in refs)
            and len(refs) == len(set(refs)), 'Invalid retained source references')


def validate_activation_record(value):
    """Validate an independently approved previous record without recursive history."""
    fields(value, ('format', 'purpose', 'version', 'sourceCommit', 'packageSha256',
                   'assetsManifestSha256', 'admissionRequestSha256', 'publication', 'documentation',
                   'website', 'previous', 'previousActivationSha256', 'retainedPublications'))
    require(type(value['format']) is int and value['format'] == 1
            and value['purpose'] == 'documentation-release-activation'
            and version_tuple(value['version']) >= (0, 1, 4), 'Invalid previous activation identity')
    require(isinstance(value['sourceCommit'], str) and re.fullmatch('[0-9a-f]{40}', value['sourceCommit']),
            'Invalid previous activation source')
    for name in ('packageSha256', 'assetsManifestSha256', 'admissionRequestSha256'):
        check_pin(value[name])
    publication_identity(value['publication'], value['version'])
    docs = value['documentation']
    fields(docs, ('handoffSha256', 'reviewSha256', 'editions'))
    check_pin(docs['handoffSha256']); check_pin(docs['reviewSha256'])
    entries = docs['editions']
    require(isinstance(entries, list) and 1 <= len(entries) <= 32, 'Invalid retained edition inventory')
    for entry in entries:
        edition_identity(entry)
    versions = [entry['version'] for entry in entries]
    require(versions == sorted(set(versions), key=version_tuple) and value['version'] in versions,
            'Invalid retained edition order or target')
    by_version = {entry['version']: entry for entry in entries}
    require(by_version[value['version']]['sourceCommit'] == value['sourceCommit'], 'Retained target source differs')
    fields(value['website'], ('repository', 'rendererCommit'))
    require(value['website']['repository'] == 'sproates/zooglass-website'
            and isinstance(value['website']['rendererCommit'], str)
            and re.fullmatch('[0-9a-f]{40}', value['website']['rendererCommit']), 'Invalid retained website identity')
    check_previous(value['previous'], value['version'], set(versions))
    retained = value['retainedPublications']
    fields(retained, set(versions) - HISTORICAL - {value['version']})
    require((value['previousActivationSha256'] is None) == (not retained), 'Previous activation chain differs')
    if retained: check_pin(value['previousActivationSha256'])
    ids = {value['publication']['releaseId']}
    for version, record in retained.items():
        fields(record, ('activationSha256', 'sourceCommit', 'packageSha256', 'assetsManifestSha256',
                        'publication', 'edition'))
        require((0, 1, 4) <= version_tuple(version) < version_tuple(value['version']),
                'Retained combined version must precede target')
        for name in ('activationSha256', 'packageSha256', 'assetsManifestSha256'):
            check_pin(record[name])
        require(encoded(record['edition']) == encoded(by_version[version])
                and record['sourceCommit'] == by_version[version]['sourceCommit'], 'Retained edition or source differs')
        publication_identity(record['publication'], version)
        require(record['publication']['releaseId'] not in ids, 'Duplicate retained GitHub release ID')
        ids.add(record['publication']['releaseId'])
    return value


def previous_publications(path, previous_pin, target):
    require((path is None) == (previous_pin is None), 'Previous activation path and pin must be paired')
    if path is None:
        return {}, set()
    value = validate_activation_record(decode(pinned(Path(path), previous_pin)))
    require(version_tuple(value['version']) < version_tuple(target), 'Previous activation must precede this release')
    entries = value['documentation']['editions']
    retained = dict(value['retainedPublications'])
    retained[value['version']] = {'activationSha256': previous_pin,
        'sourceCommit': value['sourceCommit'], 'packageSha256': value['packageSha256'],
        'assetsManifestSha256': value['assetsManifestSha256'], 'publication': value['publication'],
        'edition': next(entry for entry in entries if entry['version'] == value['version'])}
    return retained, {entry['version'] for entry in entries}


def historical_identity(version):
    """Use the committed original release/catalogue pins, never invent combined history."""
    catalogue = decode(read(ROOT / 'docs/publishing/catalogue.json'))
    rows = [row for row in catalogue['editions'] if row['version'] == version]
    require(len(rows) == 1, 'Historical catalogue entry missing or duplicated')
    expected = {key: value for key, value in rows[0].items() if key != 'documentation'}
    original = decode(read(ROOT / f'zooglass/embedded/releases/{version}.json'))
    require(expected['status'] == 'published' and expected['profiles'] == ['embedded']
            and expected['tag'] == 'embedded-v' + version
            and expected['publishedAt'][:10] == original['publicationDate']
            and expected['sourceCommit'] == original['sourceCommit']
            and original['coordinates'] == 'io.zooglass:zooglass-embedded:' + version,
            'Historical publication identity differs')
    for name in ('candidate.json', 'public-consumer-report.json'):
        require(expected['evidence'][name] == original['assets'][name], 'Historical publication evidence differs')
    return expected


def editions_from_handoff(handoff, handoff_pin, target, target_source, target_bundle_pin, retained=None):
    retained = retained or {}
    manifest = decode(pinned(handoff / 'handoff.json', handoff_pin))
    fields(manifest, ('format', 'purpose', 'catalogueSha256', 'requestSha256', 'editions'))
    require(type(manifest['format']) is int and manifest['format'] == 1
            and manifest['purpose'] == 'documentation-preview', 'Expected the original documentation handoff')
    entries = manifest['editions']
    require(isinstance(entries, list) and 1 <= len(entries) <= 32, 'Unexpected activation edition count')
    versions = []
    for entry in entries:
        edition_identity(entry)
        version = entry['version']; version_tuple(version)
        require(version in HISTORICAL or version == target or version in retained, 'Unqualified combined or historical edition')
        require(entry['bundle'] == f'editions/{version}/content.zip', 'Unexpected documentation bundle path')
        raw = read(handoff / entry['bundle'], MAX_ASSET)
        require(pin(raw) == entry['sha256'], 'Documentation bundle pin differs')
        with ZipFile(BytesIO(raw)) as archive:
            contents = decode(archive.read('manifest.json'))
        release, plan = contents['release'], contents['plan']
        require(release['version'] == version and release['sourceCommit'] == entry['sourceCommit']
                and plan['guideSourceCommit'] == entry['guideSourceCommit']
                and type(entry['documentationRevision']) is int
                and plan['documentationRevision'] == entry['documentationRevision']
                and release['artifacts'][f'zooglass-embedded-{version}-javadoc.jar']['sha256'] == entry['javadocSha256'],
                'Handoff edition provenance differs')
        if version == target:
            require(entry['sourceCommit'] == target_source and entry['sha256'] == target_bundle_pin
                    and release['status'] == 'candidate' and release['profiles'] == ['service', 'embedded'],
                    'Target documentation is not the admitted combined release')
        elif version in HISTORICAL:
            require(release == historical_identity(version), 'Historical documentation product identity differs')
        else:
            record = retained[version]
            require(encoded(entry) == encoded(record['edition']) and release['sourceCommit'] == record['sourceCommit']
                    and release['status'] == 'candidate' and release['profiles'] == ['service', 'embedded'],
                    'Previously published combined documentation changed')
        versions.append(version)
    require(versions == sorted(set(versions), key=version_tuple) and versions.count(target) == 1,
            'Activation editions must be ordered, unique and contain the target')
    require(set(versions) - HISTORICAL - {target} == set(retained), 'Prior combined editions cannot be dropped')
    return entries


def verify_handoff_review(path, expected_pin, handoff_pin, renderer_commit, editions):
    path = Path(path)
    record = decode(pinned(path, expected_pin))
    fields(record, ('format', 'status', 'handoffSha256', 'rendererCommit', 'editions', 'readerQualification'))
    expected_editions = [{'version': entry['version'], 'bundleSha256': entry['sha256'],
                          'guideSourceCommit': entry['guideSourceCommit'],
                          'documentationRevision': entry['documentationRevision']} for entry in editions]
    require(type(record['format']) is int and record['format'] == 1
            and record['status'] == 'reviewed-for-activation' and record['handoffSha256'] == handoff_pin
            and record['rendererCommit'] == renderer_commit and record['editions'] == expected_editions,
            'Full-handoff review differs from activation inputs')
    for item in record['editions']:
        require(type(item['documentationRevision']) is int, 'Invalid reviewed documentation revision')
    reference = record['readerQualification']
    fields(reference, ('path', 'sha256'))
    require(isinstance(reference['path'], str) and reference['path'] and not Path(reference['path']).is_absolute(),
            'Reader qualification path must be relative to the review record')
    reader = path.parent / reference['path']
    require(bool(pinned(reader, reference['sha256']).strip()), 'Reader qualification record is empty')
    return reader.resolve()


def prepare_activation(request, request_pin, assets, assets_pin, journal,
                       public_central_report, public_central_report_pin,
                       public_service_dir, public_service_report_pin, renderer_commit,
                       previous_state, output, *, handoff_review, handoff_review_pin,
                       github=None, central=None, previous_activation=None, previous_activation_pin=None, body=None, public_browser=None):
    previous_state = decode(encoded(previous_state))
    admitted, central_publisher, github_publisher = context(request, request_pin, assets, assets_pin, journal,
                                                          github=github, central=central)
    handoff = handoff_path(request, request_pin)
    assets, output = Path(assets), Path(output).absolute()
    require(isinstance(renderer_commit, str) and re.fullmatch('[0-9a-f]{40}', renderer_commit),
            'Expected the exact reviewed website renderer commit')
    manifest = verify_assets(admitted, handoff, assets, assets_pin)
    version, source = manifest['version'], manifest['sourceCommit']
    docs = admitted.summary['documentation']
    retained, previous_versions = previous_publications(previous_activation, previous_activation_pin, version)
    editions = editions_from_handoff(handoff, docs['handoffSha256'], version, source, docs['bundleSha256'], retained)
    require(previous_versions <= {entry['version'] for entry in editions}, 'Previous catalogue editions cannot be dropped')
    reader = verify_handoff_review(handoff_review, handoff_review_pin, docs['handoffSha256'], renderer_commit, editions)
    check_previous(previous_state, version, {entry['version'] for entry in editions})
    for input_path in (*admitted.input_paths, assets, handoff, Path(journal), Path(public_central_report),
                       Path(public_service_dir), Path(handoff_review), reader,
                       *((Path(public_browser[0]),) if public_browser is not None else ()),
                       *((Path(previous_activation),) if previous_activation is not None else ())):
        protected = input_path.resolve()
        require(not output.resolve().is_relative_to(protected) and not protected.is_relative_to(output.resolve()),
                'Activation output must be separate from retained inputs and journals')
    verify_remote_report(Path(public_central_report), public_central_report_pin,
                         central_publisher.manifest, None, 'published')
    require(central_publisher.status()['deploymentState'] == 'PUBLISHED', 'Central publication is not confirmed')
    service = verify_service_report(admitted, handoff, assets, assets_pin,
                                    Path(public_service_dir), public_service_report_pin)
    published = github_publisher.verify_published(**({} if body is None else {'body': body}))
    expected_assets = {name: {'id': row['id'], 'size': row['size']} for name, row in published['assets'].items()}
    require(service['releaseId'] == published['releaseId'] and service['assets'] == expected_assets,
            'Current GitHub publication differs from qualified public service')
    client = github_publisher.client
    notes = (assets / 'release-notes.md').read_text()
    require(public_identity(client, manifest, notes, assets_pin=assets_pin, body=body) == {'releaseId': service['releaseId'], 'assets': service['assets']},
            'Unauthenticated GitHub publication differs from retained evidence')
    release = client.get_public_release('v' + version)
    require(isinstance(release, dict) and type(release.get('id')) is int
            and release['id'] == service['releaseId'] and release.get('tag_name') == 'v' + version
            and release.get('draft') is False and release.get('prerelease') is False
            and release.get('name') == 'ZooGlass ' + version
            and release.get('body') == expected_body(release, notes, manifest, assets_pin, body),
            'Published release changed during activation preparation')
    published_at = release.get('published_at')
    require(isinstance(published_at, str) and re.fullmatch(r'\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z', published_at),
            'Published GitHub release has no valid publication timestamp')
    datetime.strptime(published_at, '%Y-%m-%dT%H:%M:%SZ')
    index_path = assets / 'release-index.json'
    index = decode(pinned(index_path, manifest['files']['release-index.json']['sha256']))
    require(index['documentation'] == {'bundleSha256': docs['bundleSha256'],
            'guideSourceCommit': next(entry['guideSourceCommit'] for entry in editions if entry['version'] == version),
            'documentationRevision': next(entry['documentationRevision'] for entry in editions if entry['version'] == version),
            'handoffSha256': docs['handoffSha256'], 'handoffAsset': f'zooglass-{version}-documentation-handoff.zip'},
            'Published release index does not bind the complete handoff')
    value = {'format': 1, 'purpose': 'documentation-release-activation', 'version': version,
             'sourceCommit': source, 'packageSha256': admitted.package_sha256,
             'assetsManifestSha256': assets_pin, 'admissionRequestSha256': request_pin,
             'publication': {'repository': 'sproates/zooglass', 'releaseId': service['releaseId'],
                             'tag': 'v' + version, 'publishedAt': published_at,
                             'centralReportSha256': public_central_report_pin,
                             'serviceReportSha256': public_service_report_pin,
                             'releaseIndexSha256': manifest['files']['release-index.json']['sha256']},
             'documentation': {'handoffSha256': docs['handoffSha256'], 'reviewSha256': handoff_review_pin,
                               'editions': editions},
             'website': {'repository': 'sproates/zooglass-website', 'rendererCommit': renderer_commit},
             'previous': previous_state, 'previousActivationSha256': previous_activation_pin,
             'retainedPublications': retained}
    validate_activation_record(value)
    if 'browser' in admitted.summary:
        from browser_publication import BrowserRelease
        from public_browser import verify_report
        from documentation_closeout import latest_identity
        from site_evidence import download
        require(public_browser is not None, 'Missing public browser consumer evidence')
        report = verify_report(admitted, handoff, assets, assets_pin, Path(public_service_dir),
                               public_service_report_pin, *public_browser)
        require(report['releaseId'] == service['releaseId'], 'Browser consumer belongs to another release')
        browser = BrowserRelease.load(admitted, assets_pin, journal)
        browser.confirm(public_central_report_pin, service['releaseId'])
        prior = previous_state['websiteLatest']
        require(prior in retained and version_tuple(prior) < version_tuple(version)
                and previous_state['githubLatest'] == {'tag': 'v' + prior,
                    'id': retained[prior]['publication']['releaseId']}
                and latest_identity(client) == previous_state['githubLatest']
                and decode(download('site-deployment.json'))['latestComplete'] == prior,
                'Previous release pointers differ')
    else:
        require(public_browser is None, 'Unexpected browser evidence')
    # Recheck movable local references before freezing the request. Public outputs
    # remain independently pinned; no deployment or future hash is invented here.
    verify_assets(admitted, handoff, assets, assets_pin)
    pinned(Path(public_central_report), public_central_report_pin)
    pinned(Path(public_service_dir) / 'report.json', public_service_report_pin)
    verify_handoff_review(handoff_review, handoff_review_pin, docs['handoffSha256'], renderer_commit, editions)
    if previous_activation is not None:
        pinned(Path(previous_activation), previous_activation_pin)
    if output.exists() or output.is_symlink():
        require(read(output) == encoded(value), 'Existing activation request conflicts')
    else:
        durable_directory(output.parent)
        write_new(output, value)
    return digest(output)

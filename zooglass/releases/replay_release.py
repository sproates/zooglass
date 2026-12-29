"""Check retained 0.1.6 evidence locally. No provider clients, commands or writes."""
import argparse
import base64
import hashlib
import json
from pathlib import Path

from approval_rehearsal import Decision, simulate


JOURNAL = 'publication-journal/'
RECORDS = (
    'assets/manifest', 'activation', 'latest-approval', 'github-publication',
    'staged-consumer-report', 'public-consumer-report', 'public-browser-evidence/report',
    'public-service-evidence/report', 'hosting/results/hosting-qualification',
) + tuple(JOURNAL + name for name in (
    'admission', 'central/stage.result', 'central/promote.intent', 'central/promote.result', 'github/draft-verified',
    'npm-plan', 'npm-publish.intent', 'npm-publish.result', 'npm-latest.intent',
    'npm-publish.unconfirmed', 'npm-publish.auth-recovery', 'npm-publish.attempt-2.intent',
    'github-latest.intent', 'npm-latest.result', 'github-latest.result', 'closeout',
)) + tuple(f'{stage}/{name}' for stage in ('numbered', 'latest')
          for name in ('public-report', 'archive-receipt', 'site/site-deployment'))

# Historical evidence only. This pin includes later observations and cannot approve a release.
RECORDS_PIN = '8d9d73afccbe144a6693e8bd8d12ccb5c66954904c8939d0cb2edd7898da542f'


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def check(condition, label):
    if not condition:
        raise ValueError(f'Evidence mismatch: {label}')


def inventory(root):
    raw = {name: (root / (name + '.json')).read_bytes() for name in RECORDS}
    hashes = {name: digest(data) for name, data in raw.items()}
    check(digest(json.dumps(hashes, sort_keys=True).encode()) == RECORDS_PIN, 'record inventory')
    return {name: json.loads(data) for name, data in raw.items()}, hashes


def verify_file(path, expected):
    with path.open('rb') as stream:
        check(hashlib.file_digest(stream, 'sha256').hexdigest() == expected, path.name)


def verify_site(root, records, hashes, stage, version):
    report = records[f'{stage}/public-report']
    receipt = records[f'{stage}/archive-receipt']
    site = records[f'{stage}/site/site-deployment']
    for record in (report, receipt, site):
        check(record['activationSha256'] == hashes['activation'] and record['stage'] == stage
              and record['latestComplete'] == version, stage)
    check(report['status'] == 'passed' and report['files'] == site['files'], stage)
    check(report['siteManifestSha256'] == receipt['siteManifestSha256']
          == hashes[f'{stage}/site/site-deployment'], stage)
    verify_file(root / stage / 'site.zip', receipt['archiveSha256'])
    return len(site['files'])


def verify_npm(records, hashes, operation, latest):
    key = JOURNAL + operation
    intent, result = records[key + '.intent'], records[key + '.result']
    plan = records[JOURNAL + 'npm-plan']
    check(intent['plan'] == plan and intent['operation'] == operation, operation)
    check(result['intentSha256'] == hashes[key + '.intent']
          and result['integrity'] == plan['integrity']
          and result['tags'] == {'candidate': '0.1.6', 'latest': latest}, operation)


def verify_recovery(root, records, hashes):
    key = JOURNAL + 'npm-publish.'
    decision = records[key + 'auth-recovery']
    attempt = records[key + 'attempt-2.intent']
    failure = records[key + 'unconfirmed']
    check(failure['intentSha256'] == attempt['intentSha256'] == decision['intentSha256']
          == hashes[key + 'intent'] and decision['failureSha256'] == hashes[key + 'unconfirmed']
          and attempt['decisionSha256'] == hashes[key + 'auth-recovery']
          and attempt['approvalSha256'] == records[key + 'intent']['approvalSha256']
          and attempt['attempt'] == 2 and decision['processEnded'] is True
          and decision['authentication'] == 'expired-without-approval'
          and decision['decision'] == 'authorise-one-new-challenge', 'npm recovery')
    verify_file(root / (key + 'auth-evidence.txt'), decision['evidenceSha256'])


def verify_archive(root, records, hashes):
    plan = records[JOURNAL + 'npm-plan']
    asset = 'zooglass-browser-0.1.6.tgz'
    raw = (root / 'assets' / asset).read_bytes()
    integrity = 'sha512-' + base64.b64encode(hashlib.sha512(raw).digest()).decode()
    check(plan['archive'] == {'bytes': len(raw), 'sha256': digest(raw)}
          and plan['integrity'] == integrity and plan['assetsManifestSha256'] == hashes['assets/manifest']
          and records['assets/manifest']['files'][asset]['sha256'] == digest(raw), 'npm archive')


def verify_inputs(root, records, hashes):
    activation = records['activation']
    closed = records[JOURNAL + 'closeout']
    admission = records[JOURNAL + 'admission']
    manifest = records['assets/manifest']
    check(activation['version'] == manifest['version'] == closed['version'] == '0.1.6', 'version')
    check(activation['packageSha256'] == admission['packageSha256'] == closed['packageSha256']
          == manifest['packageSha256'], 'package')
    verify_file(root / 'package/manifest.json', admission['packageSha256'])
    verify_file(root / 'request.json', admission['requestSha256'])
    check(activation['admissionRequestSha256'] == admission['requestSha256'], 'admission')
    check(activation['assetsManifestSha256'] == hashes['assets/manifest'], 'assets')
    for name, item in manifest['files'].items():
        verify_file(root / 'assets' / name, item['sha256'])


def verify_central(root, records, hashes):
    admission = records[JOURNAL + 'admission']
    publication = records['activation']['publication']
    stage = records[JOURNAL + 'central/stage.result']
    intent = records[JOURNAL + 'central/promote.intent']
    check(intent['stagedReportSha256'] == hashes['staged-consumer-report']
          and intent['deploymentId'] == stage['deploymentId']
          and intent['bundleSha256'] == stage['bundleSha256'], 'Central intent')
    promote = records[JOURNAL + 'central/promote.result']
    check(admission['bundleSha256'] == stage['bundleSha256'], 'bundle')
    verify_file(root / 'package/embedded/bundle.zip', stage['bundleSha256'])
    check(promote['publicationRequested'] and promote['deploymentId'] == stage['deploymentId'], 'Central')
    for phase, name in [('staged', 'staged-consumer-report'), ('published', 'public-consumer-report')]:
        report = records[name]
        check(report['status'] == 'passed' and report['phase'] == phase
              and report['deploymentId'] == (stage['deploymentId'] if phase == 'staged' else None)
              and report['bundleSha256'] == stage['bundleSha256'], phase)
    check(publication['centralReportSha256'] == hashes['public-consumer-report'], 'public consumer')


def verify_downloads(root, records, hashes):
    manifest = records['assets/manifest']
    publication = records['activation']['publication']
    verify_archive(root, records, hashes)
    verify_recovery(root, records, hashes)
    github = records['github-publication']
    check(github['draft'] is False and dict(github, draft=True) == records[JOURNAL + 'github/draft-verified']
          and github['releaseId'] == publication['releaseId'], 'GitHub release')
    check({name: item['sha256'] for name, item in github['assets'].items()}
          == {name: item['sha256'] for name, item in manifest['files'].items()}, 'GitHub downloads')
    verify_npm(records, hashes, 'npm-publish', '0.1.5')
    browser = records['public-browser-evidence/report']
    check(browser['status'] == records['public-service-evidence/report']['status'] == 'passed'
          and browser['npm']['integrity'] == records[JOURNAL + 'npm-plan']['integrity']
          and browser['publicServiceReportSha256'] == publication['serviceReportSha256']
          == hashes['public-service-evidence/report'], 'public consumers')


def verify_defaults(root, records, hashes):
    approval = records['latest-approval']
    closed = records[JOURNAL + 'closeout']
    github = records['github-publication']
    intent = records[JOURNAL + 'github-latest.intent']
    check(intent['approvalSha256'] == hashes['latest-approval']
          and intent['latestSiteManifestSha256'] == hashes['latest/site/site-deployment']
          and intent['latestPublicReportSha256'] == hashes['latest/public-report']
          and intent['target'] == closed['githubLatest'], 'GitHub intent')
    counts = [verify_site(root, records, hashes, 'numbered', '0.1.5'),
              verify_site(root, records, hashes, 'latest', '0.1.6')]
    check(approval['numberedPublicReportSha256'] == hashes['numbered/public-report']
          and approval['hostingQualificationSha256'] == hashes['hosting/results/hosting-qualification']
          and approval['activationSha256'] == closed['activationSha256'] == hashes['activation'], 'approval')
    check(records[JOURNAL + 'github-latest.result']['githubLatest'] == closed['githubLatest']
          == {'tag': 'v0.1.6', 'id': github['releaseId']}, 'GitHub latest')
    verify_npm(records, hashes, 'npm-latest', '0.1.6')
    check(closed['releaseReady'] is True and closed['status'] == 'complete'
          and closed['latestPublicReportSha256'] == hashes['latest/public-report']
          and closed['browserReportSha256'] == hashes['public-browser-evidence/report']
          and closed['websiteLatest'] == closed['npmLatest'] == '0.1.6', 'closeout')
    return counts


def replay(root):
    records, hashes = inventory(root)
    verify_inputs(root, records, hashes)
    verify_central(root, records, hashes)
    verify_downloads(root, records, hashes)
    counts = verify_defaults(root, records, hashes)
    # Only project facts after every historical evidence check succeeds.
    observations = dict.fromkeys(('stage', 'central', 'github-draft', 'npm-candidate', 'github-public',
                                   'numbered', 'website-latest', 'github-latest', 'npm-latest', 'closeout'),
                                  'verified')
    manifest = records['assets/manifest']
    activation = records['activation']
    candidate = records[JOURNAL + 'admission']['requestSha256']
    return {'mode': 'offline-rehearsal', 'assets': len(manifest['files']), 'siteFileCounts': counts,
            'historicalNpmAttempts': records[JOURNAL + 'npm-publish.attempt-2.intent']['attempt'],
            'review': {'version': manifest['version'], 'source': manifest['sourceCommit'],
                       'candidate': candidate, 'previous': activation['previous']['websiteLatest']},
            'approvedTrace': simulate(candidate, observations, Decision.APPROVE),
            'deniedTrace': simulate(candidate, observations, Decision.DENY),
            'closeout': hashes[JOURNAL + 'closeout']}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path)
    print(json.dumps(replay(parser.parse_args().directory), sort_keys=True))

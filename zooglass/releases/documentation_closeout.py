"""Ordered documentation/latest gates; website deployment is explicitly performed separately."""
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path

from browser_closeout import require_browser
from admission import decode, pinned, require
from github_client import GitHubClient, observe_after_write
from github_publication import GitHubPublication, promotion_lock, durable_directory, read_json, write_new
from pages_evidence import verify_deployment
from release_assets import encoded
from site_evidence import activation_value, verify_report, check_public, download
from hosting_qualification import verify_report as verify_hosting


@dataclass(frozen=True)
class DeploymentEvidence:
    site: Path
    site_pin: str
    report: Path
    report_pin: str
    receipt: Path
    receipt_pin: str
    run_id: int
    deployment_id: int

    def verify(self, activation, activation_pin, stage, *, pages=None, fetch=download):
        result = verify_report(self.report, self.report_pin, self.site, self.site_pin, activation, activation_pin, stage)
        observed = verify_deployment(self.receipt, self.receipt_pin, self.run_id, self.deployment_id,
                                     self.site_pin, activation_pin, stage, result['latestComplete'], client=pages)
        check_public(self.site, self.site_pin, activation, activation_pin, stage, fetch=fetch)
        return observed


def latest_identity(client):
    value = client.get_latest()
    require(isinstance(value, dict) and type(value.get('id')) is int and value['id'] > 0
            and isinstance(value.get('tag_name'), str) and value.get('draft') is False
            and value.get('prerelease') is False, 'Missing or invalid current GitHub latest')
    return {'id': value['id'], 'tag': value['tag_name']}


def approval_value(activation, activation_pin, numbered, hosting_pin):
    return {'format': 1, 'purpose': 'documentation-latest-approval', 'activationSha256': activation_pin,
            'hostingQualificationSha256': hosting_pin,
            'numberedSiteManifestSha256': numbered.site_pin, 'numberedPublicReportSha256': numbered.report_pin,
            'previous': activation['previous'], 'version': activation['version'],
            'releaseId': activation['publication']['releaseId'], 'tag': activation['publication']['tag']}


def prepare_latest(activation, activation_pin, numbered, output, hosting_report, hosting_pin, *,
                   github=None, pages=None, hosting=None, fetch=download, browser=None):
    client = github or GitHubClient()
    value = activation_value(activation, activation_pin)
    deployed = numbered.verify(activation, activation_pin, 'numbered', pages=pages, fetch=fetch)
    verify_hosting(hosting_report, hosting_pin, deployed['sourceCommit'], client=hosting)
    require(latest_identity(client) == value['previous']['githubLatest'], 'GitHub latest changed before approval')
    record = approval_value(value, activation_pin, numbered, hosting_pin)
    require_browser(value, browser)
    output = Path(output)
    sources = [Path(activation), numbered.site, numbered.report, numbered.receipt, Path(hosting_report)]
    if browser:
        sources.extend((browser.request, browser.assets, browser.consumer, browser.service, browser.journal))
    for source in sources:
        require(not output.resolve().is_relative_to(source.resolve())
                and not source.resolve().is_relative_to(output.resolve()), 'Latest approval overlaps evidence')
    if browser:
        with promotion_lock(browser.journal):
            browser.before_latest(value, sha256(encoded(record)).hexdigest(), prepare=True)
    if output.exists():
        require(output.read_bytes() == encoded(record), 'Existing latest approval differs')
    else:
        durable_directory(output.parent)
        write_new(output, record)
    return sha256(encoded(record)).hexdigest()


def promote_github(activation, activation_pin, numbered, latest, approval, approval_pin,
                   assets, assets_pin, journal, hosting_report, hosting_pin, *, github=None, pages=None, hosting=None, fetch=download, body=None,
                   browser=None, recheck_only=False):
    value = activation_value(activation, activation_pin)
    require_browser(value, browser)
    if browser:
        require(browser.journal.resolve() == Path(journal).resolve() and browser.assets.resolve() == Path(assets).resolve(),
                'Browser evidence paths differ from promotion')
    require(value['assetsManifestSha256'] == assets_pin, 'Assets differ from activation')
    require(decode(pinned(Path(approval), approval_pin)) == approval_value(value, activation_pin, numbered, hosting_pin),
            'Latest approval differs from numbered evidence')
    # Revalidate retained numbered evidence; its hosting state is now deliberately replaced by latest.
    verify_report(numbered.report, numbered.report_pin, numbered.site, numbered.site_pin,
                  activation, activation_pin, 'numbered')
    journal = Path(journal).resolve()
    for source in (Path(activation), Path(assets), Path(approval), numbered.site, latest.site,
                   numbered.report, numbered.receipt, latest.report, latest.receipt):
        require(not journal.is_relative_to(source.resolve()) and not source.resolve().is_relative_to(journal),
                'Promotion journal overlaps evidence')
    client = github or GitHubClient()
    target = {'id': value['publication']['releaseId'], 'tag': value['publication']['tag']}
    intent = {'format': 1, 'activationSha256': activation_pin, 'approvalSha256': approval_pin,
              'previous': value['previous']['githubLatest'], 'target': target,
              'latestSiteManifestSha256': latest.site_pin, 'latestPublicReportSha256': latest.report_pin}
    with promotion_lock(journal):
        observed_site = latest.verify(activation, activation_pin, 'latest', pages=pages, fetch=fetch)
        verify_hosting(hosting_report, hosting_pin, observed_site['sourceCommit'], client=hosting)
        published = GitHubPublication(Path(assets), assets_pin, journal / 'github', client=client, browser=browser is not None).verify_published(**({} if body is None else {'body': body}))
        require(published['releaseId'] == target['id'] and published['tag'] == target['tag']
                and published['sourceCommit'] == value['sourceCommit'], 'Published release differs from activation')
        marker = journal / 'github-latest.intent.json'
        present = marker.exists() or marker.is_symlink()
        if present:
            require(read_json(marker) == intent, 'Latest mutation belongs to another activation')
        if browser and not recheck_only:
            browser.before_latest(value, approval_pin)
        current = latest_identity(client)
        if current == target:
            require(present, 'Latest changed outside this journal; reconcile explicitly')
        else:
            require(current == intent['previous'], 'GitHub latest changed; refusing stale promotion')
            require(not recheck_only, 'Cannot repeat GitHub promotion')
            require(not present, 'Ambiguous latest mutation; inspect before retrying')
            write_new(marker, intent)
            client.promote_latest(target['id'])
            observed = observe_after_write(lambda: latest_identity(client),
                                           lambda identity: identity == intent['previous'], 'GitHub latest promotion')
            require(observed == target, 'GitHub latest outcome is not confirmed')
        require(sha256(fetch('site-deployment.json')).hexdigest() == latest.site_pin,
                'Website latest changed during GitHub promotion')
        result = {'format': 1, 'status': 'latest-promoted', 'releaseReady': False,
                  'activationSha256': activation_pin, 'githubLatest': target,
                  'websiteLatest': value['version'], 'website': observed_site,
                  'hostingQualificationSha256': hosting_pin, 'pending': ['npm-latest', 'closeout'] if browser else ['closeout']}
        path = journal / 'github-latest.result.json'
        if path.exists():
            require(read_json(path) == result, 'Latest result differs from retained evidence')
        else:
            write_new(path, result)
        return result


def complete(activation, activation_pin, numbered, latest, approval, approval_pin,
             assets, assets_pin, journal, hosting_report, hosting_pin, *, npm_operation=None, approved_npm_pin=None, **clients):
    journal = Path(journal).resolve()
    require((journal / 'github-latest.result.json').is_file(), 'Complete latest promotion before closeout')
    value = activation_value(activation, activation_pin)
    target = {'id': value['publication']['releaseId'], 'tag': value['publication']['tag']}
    expected_intent = {'format': 1, 'activationSha256': activation_pin, 'approvalSha256': approval_pin,
                      'previous': value['previous']['githubLatest'], 'target': target,
                      'latestSiteManifestSha256': latest.site_pin, 'latestPublicReportSha256': latest.report_pin}
    require(read_json(journal / 'github-latest.intent.json') == expected_intent,
            'Closeout requires the matching completed promotion intent')
    observed = read_json(journal / 'github-latest.result.json')
    require(observed.get('format') == 1 and observed.get('status') == 'latest-promoted'
            and observed.get('releaseReady') is False and observed.get('activationSha256') == activation_pin
            and observed.get('githubLatest') == target and observed.get('websiteLatest') == value['version']
            and observed.get('hostingQualificationSha256') == hosting_pin,
            'Closeout requires matching completed promotion evidence')
    # Existing intent/result are mandatory: this recheck cannot start another promotion.
    result = promote_github(activation, activation_pin, numbered, latest, approval, approval_pin,
                           assets, assets_pin, journal, hosting_report, hosting_pin, recheck_only=True, **clients)
    value = activation_value(activation, activation_pin)
    browser = clients.get('browser')
    client = clients.get('github') or GitHubClient()
    fetch = clients.get('fetch', download)

    def recheck():
        require(latest_identity(client) == result['githubLatest']
                and sha256(fetch('site-deployment.json')).hexdigest() == latest.site_pin,
                'Official pointers changed before closeout')

    if npm_operation:
        require(browser is not None and npm_operation in ('prepare-npm-latest', 'promote-npm-latest'),
                'Expected browser promotion')
        require((npm_operation == 'prepare-npm-latest') == (approved_npm_pin is None),
                'npm promotion requires its own approval')
        return browser.promote(value, approval_pin, result, approved_npm_pin, recheck)
    closed = {'format': 1, 'status': 'complete', 'releaseReady': True,
              'version': value['version'], 'sourceCommit': value['sourceCommit'],
              'packageSha256': value['packageSha256'], 'activationSha256': activation_pin,
              'website': result['website'], 'websiteLatest': value['version'],
              'githubLatest': result['githubLatest'], 'latestSiteManifestSha256': latest.site_pin,
              'latestPublicReportSha256': latest.report_pin, 'hostingQualificationSha256': hosting_pin}
    with promotion_lock(journal):
        if browser:
            release, evidence = browser.promotion(value, approval_pin, result)
            publication = value['publication']
            tags = release.confirm(publication['centralReportSha256'], publication['releaseId'], latest_pin=evidence)
            closed.update(npmLatest=tags['latest'], browserReportSha256=browser.consumer_pin)
        recheck()
        path = journal / 'closeout.json'
        if path.exists():
            require(read_json(path) == closed, 'Closeout belongs to another release')
        else:
            write_new(path, closed)
    return closed

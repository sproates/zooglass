"""Keep private operator evidence separate from the public website activation."""
from dataclasses import dataclass
from pathlib import Path

from admission import inspect_admission, require
from browser_publication import BrowserRelease, publication_digest, retain
from coordinated_publication import handoff_path
from github_publication import read_json
import npm_publication as npm
import npm_registry as registry
import public_browser
from release_assets import encoded, pin


def require_browser(value, evidence):
    require((value['version'] != '0.1.4') == (evidence is not None),
            'Browser evidence must accompany every browser release')


@dataclass(frozen=True)
class BrowserEvidence:
    request: Path
    assets: Path
    service: Path
    consumer: Path
    consumer_pin: str
    journal: Path
    observe_only: bool = False
    recovery_pin: str | None = None

    def __post_init__(self):
        journal = self.journal.resolve()
        for source in (self.request, self.assets, self.consumer, self.service):
            require(not journal.is_relative_to(source.resolve()) and not source.resolve().is_relative_to(journal),
                    'Browser journal overlaps evidence')

    def verify(self, value):
        publication = value['publication']
        request_pin = value['admissionRequestSha256']
        admitted = inspect_admission(self.request, request_pin)
        report = public_browser.verify_report(
            admitted, handoff_path(self.request, request_pin), self.assets, value['assetsManifestSha256'],
            self.service, publication['serviceReportSha256'], self.consumer, self.consumer_pin)
        require(report['releaseId'] == publication['releaseId'] and report['version'] == value['version']
                and report['sourceCommit'] == value['sourceCommit']
                and admitted.package_sha256 == value['packageSha256'], 'Browser release differs from activation')
        return BrowserRelease.load(admitted, value['assetsManifestSha256'], self.journal)

    def binding(self, value, approval_pin):
        release = self.verify(value)
        plan, _ = release.approved()
        return release, {'approvalSha256': approval_pin, 'consumerSha256': self.consumer_pin,
                         'planSha256': pin(encoded(plan)), 'previousTags': plan['previousTags']}

    def before_latest(self, value, approval_pin, *, prepare=False):
        release, binding = self.binding(value, approval_pin)
        publication = value['publication']
        release.confirm(publication['centralReportSha256'], publication['releaseId'])
        path = self.journal / 'browser-latest.json'
        if prepare:
            retain(path, binding)
        else:
            require(read_json(path) == binding, 'Browser latest approval changed')

    def promotion(self, value, approval_pin, github_result):
        release, binding = self.binding(value, approval_pin)
        require(read_json(self.journal / 'browser-latest.json') == binding, 'Browser latest approval changed')
        evidence = pin(encoded({'browser': binding, 'github': github_result}))
        return release, evidence

    def promote(self, value, approval_pin, github_result, approved_pin, recheck):
        release, evidence = self.promotion(value, approval_pin, github_result)
        plan, _ = release.approved()
        publication = value['publication']

        def prerequisites(operation):
            # A lost response may already have advanced latest. Check the completed
            # candidate intent here and let advance reconcile the current tag map.
            candidate = {**plan['previousTags'], registry.TAG: value['version']}
            prior = publication_digest(publication['centralReportSha256'], publication)
            npm.verify_completed(self.journal, plan, 'npm-publish', candidate, prior)
            recheck()
            return evidence

        if approved_pin is None:
            release.confirm(publication['centralReportSha256'], publication['releaseId'])
            return {'operation': 'npm-latest', 'plan': plan, 'prerequisitesSha256': evidence,
                    'approvalSha256': npm.approval_digest('npm-latest', plan, evidence)}
        if not self.observe_only:
            registry.require_terminal()
        return npm.advance(self.journal, **release.inputs(), operation='npm-latest',
                           approval_pin=approved_pin, verify_prerequisites=prerequisites, observe_only=self.observe_only,
                           recovery_pin=self.recovery_pin)

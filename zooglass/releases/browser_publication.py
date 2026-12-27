"""Join admitted browser bytes to Central, GitHub and npm publication evidence."""
from dataclasses import dataclass
from pathlib import Path

from admission import Admission, require
from github_publication import promotion_lock, read_json, write_new
import npm_publication as npm
import npm_registry as registry
from npm_owner import check_owner
from release_assets import encoded, pin
from remote_consumer import verify_remote_report


# The historical observation must never relax the checks for a subsequent plan.
FIRST_PLAN = '8ed3df16019b9b4915c09e59645b9c05536fbd8e0e9170c5f467254f44c78aaf'


def retain(path, record):
    if path.exists() or path.is_symlink():
        require(encoded(read_json(path)) == encoded(record), 'Conflicting browser journal: ' + path.name)
    else:
        write_new(path, record)


def preflight(admitted, assets_pin, journal, account):
    """Freeze the observed prior tags before promoting the Central deployment."""
    journal = Path(journal).resolve()
    with promotion_lock(journal):
        check_owner(account)
        version = admitted.summary['version']
        tags, present = registry.observe(version)
        require(not present, 'Browser version already published')
        release = BrowserRelease(admitted, assets_pin, journal, account, tags)
        identity, _ = npm.plan(**release.inputs())
        retain(release.journal / 'npm-plan.json', identity)
        return {'plan': identity, 'planSha256': pin(encoded(identity))}


@dataclass(frozen=True)
class BrowserRelease:
    admitted: Admission
    assets_pin: str
    journal: Path
    account: str
    tags: dict

    @classmethod
    def load(cls, admitted, assets_pin, journal):
        journal = Path(journal).resolve()
        identity = read_json(journal / 'npm-plan.json')
        return cls(admitted, assets_pin, journal, identity['account'], identity['previousTags'])

    def inputs(self):
        return dict(directory=self.admitted.browser_directory,
                    browser_pin=self.admitted.summary['browser']['manifestSha256'],
                    package_pin=self.admitted.package_sha256, assets_pin=self.assets_pin,
                    account=self.account, previous_tags=self.tags)

    def plan(self):
        identity, raw = npm.plan(**self.inputs())
        require(read_json(self.journal / 'npm-plan.json') == identity, 'Browser plan changed')
        return identity, raw

    def before_central(self, approved_pin):
        identity, raw = self.plan()
        require(pin(encoded(identity)) == approved_pin, 'Central approval names another npm plan')
        check_owner(self.account)
        require(registry.observe(identity['version'], raw) == (self.tags, False), 'npm state changed before Central')
        retain(self.journal / 'npm-plan-approved.json', {'planSha256': approved_pin})

    def approved(self):
        identity, raw = self.plan()
        require(read_json(self.journal / 'npm-plan-approved.json') == {'planSha256': pin(encoded(identity))},
                'Unexpected approved npm plan')
        return identity, raw

    def publish(self, central, github, report, report_pin, approved_pin, *, observe_only=False, recovery_pin=None):
        def prerequisites(operation):
            verify_remote_report(Path(report), report_pin, central.manifest, None, 'published')
            require(central.status()['deploymentState'] == 'PUBLISHED', 'Central publication is not confirmed')
            return publication_digest(report_pin, github.verify_draft())

        identity, _ = self.approved()
        if approved_pin is None:
            evidence_pin = prerequisites('npm-publish')
            return {'operation': 'npm-publish', 'plan': identity, 'prerequisitesSha256': evidence_pin,
                    'approvalSha256': npm.approval_digest('npm-publish', identity, evidence_pin)}
        if not observe_only:
            registry.require_terminal()
        return npm.advance(self.journal, **self.inputs(), operation='npm-publish', approval_pin=approved_pin,
                           verify_prerequisites=prerequisites, observe_only=observe_only, recovery_pin=recovery_pin)

    def confirm(self, central_pin, release_id, *, latest_pin=None):
        """Observation only. Never create an intent or repair a missing result."""
        identity, raw = self.approved()
        version = identity['version']
        candidate = {**self.tags, registry.TAG: version}
        evidence = publication_digest(central_pin, {'releaseId': release_id})
        if pin(encoded(identity)) == FIRST_PLAN:
            return self._confirm_first_release(identity, raw, evidence, latest_pin)
        npm.verify_completed(self.journal, identity, 'npm-publish', candidate, evidence)
        expected = candidate
        if latest_pin is not None:
            expected = {**candidate, 'latest': version}
            npm.verify_completed(self.journal, identity, 'npm-latest', expected, latest_pin)
        check_owner(self.account)
        require(registry.observe(version, raw) == (expected, True), 'Unexpected public npm state')
        return expected

    def _confirm_first_release(self, identity, raw, evidence, latest_pin):
        """Read the original 0.1.5 journal. npm attached latest on first publish."""
        tags = {'candidate': '0.1.5', 'latest': '0.1.5'}
        require(read_json(self.journal / 'npm-first-publication.json') == {
            'observedTags': tags, 'placeholderSha256': registry.STUB_SHA256,
            'planSha256': FIRST_PLAN, 'requestedTag': 'candidate'}, 'Unexpected first npm publication')
        npm.verify_completed(self.journal, identity, 'npm-publish', tags, evidence)
        if latest_pin is not None:
            require(read_json(self.journal / 'npm-latest.observed.json') == {
                'operation': 'confirm-existing-npm-latest', 'planSha256': FIRST_PLAN,
                'prerequisitesSha256': latest_pin, 'tags': tags,
                'approvalSha256': npm.approval_digest('npm-latest', identity, latest_pin)},
                'Missing first npm latest observation')
        check_owner(self.account)
        require(registry.observe(identity['version'], raw) == (tags, True), 'Unexpected public npm state')
        return tags


def publication_digest(central_pin, draft):
    return pin(encoded({'publicCentralReportSha256': central_pin, 'releaseId': draft['releaseId']}))

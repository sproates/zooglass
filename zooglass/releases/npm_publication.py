"""Internal npm steps. The coordinated caller supplies fresh prerequisite evidence."""
from hashlib import sha256
from pathlib import Path
import re
import time

import browser_candidate
import npm_recovery
import npm_registry as registry
from admission import read, require
from compatibility_manifest import check_pin
from coordinates import validate_version
from github_publication import promotion_lock, read_json, write_new
from npm_owner import check_owner
from release_assets import encoded


def plan(directory, browser_pin, package_pin, assets_pin, account, previous_tags):
    """Bind the exact approved inputs and prior distribution tags to both operations."""
    check_pin(package_pin)
    check_pin(assets_pin)
    manifest = browser_candidate.verify(directory, browser_pin, purpose=browser_candidate.RELEASE)
    version = manifest['version']
    require(manifest['signedPackageSha256'] == package_pin, 'Unexpected coordinated package')
    require(re.fullmatch(r'[a-z0-9][a-z0-9._-]*', account), 'Invalid npm owner')
    for tag, prior in previous_tags.items():
        validate_version(prior, release=True)
        require(re.fullmatch(r'[a-z][a-z0-9._-]*', tag)
                and tuple(map(int, prior.split('.'))) < tuple(map(int, version.split('.'))),
                'Unexpected npm tag or stale version')
    name, _ = browser_candidate.filenames(version)
    raw = read(directory / 'downloads' / name)
    archive = {'bytes': len(raw), 'sha256': sha256(raw).hexdigest()}
    require(manifest['files'][name] == archive, 'Changed npm transfer')
    registry.validate_archive(raw, version)
    return {'format': 1, 'registry': registry.REGISTRY, 'package': registry.NAME,
            'version': version, 'account': account, 'previousTags': dict(previous_tags),
            'tag': registry.TAG, 'integrity': registry.integrity(raw), 'archive': archive,
            'browserManifestSha256': browser_pin, 'packageSha256': package_pin,
            'assetsManifestSha256': assets_pin}, raw


def _matches(path, expected):
    if not path.exists() and not path.is_symlink():
        return False
    require(encoded(read_json(path)) == encoded(expected), 'Conflicting npm journal entry')
    return True


def approval_digest(operation, identity, evidence_pin):
    check_pin(evidence_pin)
    value = {'operation': operation, 'plan': identity, 'prerequisitesSha256': evidence_pin}
    return sha256(encoded(value)).hexdigest()


def _readback(version, raw, prior, expected):
    # A successful CLI exit can precede registry visibility. Never repeat the write.
    for delay in (0, 2, 4, 8, 16, 30, 30, 30):
        if delay:
            time.sleep(delay)
        observed = registry.observe(version, raw)
        if observed == expected:
            return
        require(observed == prior, 'Unconfirmed npm write. Unexpected registry change.')
    raise ValueError('Unconfirmed npm write. Use read-only reconciliation after processing.')


def advance(journal, *, directory, browser_pin, package_pin, assets_pin, account, previous_tags,
            operation, approval_pin, verify_prerequisites, observe_only=False, recovery_pin=None):
    """Reconcile a single approved step. Never repeat a write with an unresolved intent.

    The caller supplies an independently approved digest. Its callback rechecks
    upstream evidence under the shared lock and returns its digest, even on resume.
    """
    require(operation in ('npm-publish', 'npm-latest'), 'Unknown npm operation')
    require(not (observe_only and recovery_pin is not None), 'Conflicting recovery options')
    check_pin(approval_pin)
    journal = Path(journal).resolve()
    require(not journal.is_relative_to(directory.resolve()) and not directory.resolve().is_relative_to(journal),
            'Publication journal overlaps transfer')
    with promotion_lock(journal):
        identity, raw = plan(directory, browser_pin, package_pin, assets_pin, account, previous_tags)
        evidence_pin = verify_prerequisites(operation)
        require(approval_pin == approval_digest(operation, identity, evidence_pin),
                'npm approval differs from observed prerequisites or plan')
        version = identity['version']
        before = identity['previousTags']
        candidate = {**before, registry.TAG: version}
        if operation == 'npm-latest':
            publication = read_json(journal / 'npm-publish.intent.json')
            check_pin(publication.get('approvalSha256'))
            require(publication == {'operation': 'npm-publish', 'plan': identity,
                                    'approvalSha256': publication['approvalSha256']}
                    and _matches(journal / 'npm-publish.result.json', _result(identity, candidate, publication)),
                    'Missing npm publication evidence')
            before = candidate
        after = candidate if operation == 'npm-publish' else {**candidate, 'latest': version}
        intent = {'operation': operation, 'plan': identity, 'approvalSha256': approval_pin}
        marker = journal / f'{operation}.intent.json'
        result = journal / f'{operation}.result.json'
        expected = _result(identity, after, intent)
        started = _matches(marker, intent)
        completed = _matches(result, expected)
        require(not completed or started, 'Missing npm intent')
        require(started or not observe_only, 'Missing npm intent to reconcile')
        if recovery_pin is not None:
            require(started and not completed, 'Expected an unresolved npm intent')
        check_owner(account)
        prior = (before, operation == 'npm-latest')
        observed = registry.observe(version, raw)
        if started and (recovery_pin is None or observed == (after, True)):
            require(observed == (after, True), 'Unresolved npm intent. Inspect without retrying.')
        else:
            require(observed == prior, 'Unexpected prior npm state')
            if started:
                npm_recovery.reserve(journal, intent, recovery_pin)
            else:
                write_new(marker, intent)
            try:
                if operation == 'npm-publish':
                    registry.publish(version, raw)
                else:
                    registry.promote(version)
            except registry.UnconfirmedWrite:
                if not started:
                    npm_recovery.record_failure(journal, intent)
                raise
            check_owner(account)
            _readback(version, raw, prior, (after, True))
        if not completed:
            write_new(result, expected)
        return expected


def _result(identity, tags, intent):
    return {'intentSha256': sha256(encoded(intent)).hexdigest(), 'tags': tags,
            'integrity': identity['integrity']}


def verify_completed(journal, identity, operation, tags, evidence_pin):
    intent = {'operation': operation, 'plan': identity,
              'approvalSha256': approval_digest(operation, identity, evidence_pin)}
    require(_matches(journal / f'{operation}.intent.json', intent)
            and _matches(journal / f'{operation}.result.json', _result(identity, tags, intent)),
            'Missing completed npm operation')

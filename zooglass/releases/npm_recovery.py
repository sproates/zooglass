"""One reviewed authentication recovery per operation, never a timeout retry."""
from hashlib import sha256
import secrets
import tempfile

from admission import decode, fields, pinned, require
from github_publication import write_new
from compatibility_manifest import check_pin
from release_assets import encoded
from npm_owner import query


def add_options(parser):
    options = parser.add_mutually_exclusive_group()
    options.add_argument('--observe-only', action='store_true',
                         help='Reconcile an existing intent without invoking an npm write')
    options.add_argument('--approved-auth-recovery-sha256',
                         help='Pin a reviewed decision authorising one replacement authentication attempt')


def check_account(intent):
    """Reject owner-visible processing or tag drift even while public reads lag."""
    plan = intent['plan']
    with tempfile.TemporaryDirectory() as directory:
        profile = decode(query(directory, 'profile', 'get', 'tfa', '--json'))
        require(isinstance(profile, dict) and isinstance(profile.get('tfa'), dict)
                and profile['tfa'].get('mode') == 'auth-and-writes',
                'Expected two-factor authentication for writes')
        if not plan['previousTags'] and intent['operation'] == 'npm-publish':
            packages = decode(query(directory, 'access', 'list', 'packages', 'zooglass', '--json'))
            require(isinstance(packages, dict) and plan['package'] not in packages and 'error' not in packages,
                    'Package may be processing already')
            return
        versions = decode(query(directory, 'view', plan['package'], 'versions', '--json'))
        tags = decode(query(directory, 'view', plan['package'], 'dist-tags', '--json'))
        latest = intent['operation'] == 'npm-latest'
        expected = dict(plan['previousTags'])
        if latest:
            expected['candidate'] = plan['version']
        require(isinstance(versions, list) and versions and (plan['version'] in versions) == latest
                and tags == expected, 'Owner-visible registry state changed')


def record_failure(journal, intent):
    # Bind the decision to a particular failed invocation. Do not log CLI output.
    write_new(journal / f"{intent['operation']}.unconfirmed.json",
              {'intentSha256': sha256(encoded(intent)).hexdigest(), 'attemptId': secrets.token_hex(32)})


def reserve(journal, intent, decision_pin):
    """The operator attests to the outcome. Registry absence alone cannot prove it."""
    operation = intent['operation']
    decision = decode(pinned(journal / f'{operation}.auth-recovery.json', decision_pin))
    intent_pin = sha256(encoded(intent)).hexdigest()
    expected = {'operation': operation, 'intentSha256': intent_pin, 'processEnded': True,
                'authentication': 'expired-without-approval', 'decision': 'authorise-one-new-challenge'}
    fields(decision, set(expected) | {'evidenceSha256', 'failureSha256'})
    failure = decode(pinned(journal / f'{operation}.unconfirmed.json', decision['failureSha256']))
    fields(failure, ('intentSha256', 'attemptId'))
    check_pin(failure['attemptId'])
    require(failure['intentSha256'] == intent_pin, 'Unconfirmed attempt belongs to another intent')
    expected.update(evidenceSha256=decision['evidenceSha256'], failureSha256=decision['failureSha256'])
    require(encoded(decision) == encoded(expected),
            'Authentication recovery decision differs from this intent')
    evidence = pinned(journal / f'{operation}.auth-evidence.txt', decision['evidenceSha256'])
    require(evidence.strip(), 'Missing operator evidence')
    marker = journal / f'{operation}.attempt-2.intent.json'
    require(not marker.exists() and not marker.is_symlink(), 'Authentication recovery already used')
    check_account(intent)
    write_new(marker, {'operation': operation, 'attempt': 2, 'intentSha256': intent_pin,
                       'decisionSha256': decision_pin, 'approvalSha256': intent['approvalSha256']})

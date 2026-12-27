"""Pinned request CLI for documentation activation, verification and release closeout."""
import argparse
import json
from pathlib import Path

import npm_recovery
from admission import decode, fields, pinned, require
from compatibility_manifest import check_pin
from browser_closeout import BrowserEvidence
from activation import prepare_activation
from documentation_closeout import DeploymentEvidence, prepare_latest, promote_github, complete
from hosting_qualification import qualify
from site_evidence import verify_public_site
from release_page import load_revision

NPM_COMMANDS = ('prepare-npm-latest', 'promote-npm-latest')
COMMANDS = (*NPM_COMMANDS, 'prepare-activation', 'qualify-hosting', 'verify-numbered', 'verify-latest',
            'prepare-latest', 'promote-github-latest', 'closeout')


def path(base, value):
    require(isinstance(value, str) and value and not Path(value).is_absolute()
            and '\\' not in value and not any(ord(c) < 32 or ord(c) == 127 for c in value),
            'Expected a relative evidence path')
    return (base / value).resolve()


def reference(base, value):
    fields(value, ('path', 'sha256'))
    check_pin(value['sha256'])
    return path(base, value['path']), value['sha256']


def deployment(base, value):
    fields(value, ('site', 'report', 'receipt', 'runId', 'deploymentId'))
    for key in ('runId', 'deploymentId'):
        require(type(value[key]) is int and 0 < value[key] < 2**63, 'Invalid deployment identifier')
    return DeploymentEvidence(*reference(base, value['site']), *reference(base, value['report']),
                              *reference(base, value['receipt']), value['runId'], value['deploymentId'])


def execute(command, request_path, request_pin, approved_activation_pin=None, approved_npm_pin=None,
            *, observe_only=False, recovery_pin=None):
    require(command == 'promote-npm-latest' or (not observe_only and recovery_pin is None),
            'npm recovery only applies to npm latest promotion')
    require(command in COMMANDS, 'Unknown documentation operation')
    request_path = Path(request_path)
    value = decode(pinned(request_path, request_pin))
    base = request_path.resolve().parent
    common = {'format', 'command'}
    shapes = {
        'prepare-activation': {'admission', 'assets', 'journal', 'publicCentralReport', 'publicService',
            'rendererCommit', 'previous', 'output', 'handoffReview', 'previousActivation'},
        'qualify-hosting': {'qualification', 'productionSource', 'output'},
        'verify-numbered': {'activation', 'site', 'output'},
        'verify-latest': {'activation', 'site', 'output'},
        'prepare-latest': {'activation', 'numbered', 'hostingReport', 'output'},
        'promote-github-latest': {'activation', 'numbered', 'latest', 'approval', 'assets', 'journal', 'hostingReport'},
        'closeout': {'activation', 'numbered', 'latest', 'approval', 'assets', 'journal', 'hostingReport'},
    }
    for name in NPM_COMMANDS:
        shapes[name] = shapes['closeout']
    browser_args = {}
    if 'publicBrowser' in value and command == 'prepare-activation':
        shapes[command].add('publicBrowser')
        browser_args['public_browser'] = reference(base, value['publicBrowser'])
    if 'browser' in value and command in (*NPM_COMMANDS, 'prepare-latest', 'promote-github-latest', 'closeout'):
        shapes[command] = shapes[command] | {'browser'}
        browser = value['browser']
        fields(browser, ('admission', 'assets', 'service', 'consumer', 'journal'))
        browser_args['browser'] = BrowserEvidence(
            path(base, browser['admission']), path(base, browser['assets']), path(base, browser['service']),
            *reference(base, browser['consumer']), path(base, browser['journal']), observe_only, recovery_pin)
    require((command == 'promote-npm-latest') == (approved_npm_pin is not None),
            'Explicit npm approval applies only to npm promotion')
    editorial = {'pageRevision'} if 'pageRevision' in value else set()
    require(not editorial or command in (*NPM_COMMANDS, 'prepare-activation', 'promote-github-latest', 'closeout'),
            'Page revision is not used by this operation')
    fields(value, common | shapes[command] | editorial)
    revision = load_revision(*reference(base, value['pageRevision'])) if editorial else None
    body_args = {} if revision is None else {'body': revision.current}
    if revision is not None:
        revision.separate_outputs(*(path(base, value[key]) for key in ('journal', 'output') if key in value))

    def checked(result):
        if revision is not None:
            revision.recheck()
        return result
    require(type(value['format']) is int and value['format'] == 1 and value['command'] == command,
            'Documentation request operation differs')
    require(approved_activation_pin is None or command == 'promote-github-latest',
            'Approval applies only to GitHub latest promotion')
    if command == 'prepare-activation':
        prior = (None, None) if value['previousActivation'] is None else reference(base, value['previousActivation'])
        review = reference(base, value['handoffReview'])
        return checked(prepare_activation(*reference(base, value['admission']), *reference(base, value['assets']),
            path(base, value['journal']), *reference(base, value['publicCentralReport']),
            *reference(base, value['publicService']), value['rendererCommit'], value['previous'],
            path(base, value['output']), handoff_review=review[0], handoff_review_pin=review[1],
            previous_activation=prior[0], previous_activation_pin=prior[1], **browser_args, **body_args))
    if command == 'qualify-hosting':
        return qualify(*reference(base, value['qualification']), value['productionSource'], path(base, value['output']))
    activation = reference(base, value['activation'])
    if command.startswith('verify-'):
        return verify_public_site(*reference(base, value['site']), *activation,
                                  command.removeprefix('verify-'), path(base, value['output']))
    numbered = deployment(base, value['numbered'])
    hosting = reference(base, value['hostingReport'])
    if command == 'prepare-latest':
        return prepare_latest(*activation, numbered, path(base, value['output']), *hosting, **browser_args)
    if command == 'promote-github-latest':
        check_pin(approved_activation_pin)
        require(approved_activation_pin == activation[1], 'Approval names another activation')
    if command in NPM_COMMANDS:
        browser_args.update(npm_operation=command, approved_npm_pin=approved_npm_pin)
    operation = promote_github if command == 'promote-github-latest' else complete
    return checked(operation(*activation, numbered, deployment(base, value['latest']),
                     *reference(base, value['approval']), *reference(base, value['assets']),
                     path(base, value['journal']), *hosting, **browser_args, **body_args))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=COMMANDS)
    parser.add_argument('--request', type=Path, required=True)
    parser.add_argument('--request-sha256', required=True)
    parser.add_argument('--approved-activation-sha256')
    parser.add_argument('--approved-npm-sha256')
    npm_recovery.add_options(parser)
    args = parser.parse_args(argv)
    result = execute(args.command, args.request, args.request_sha256, args.approved_activation_sha256,
                     args.approved_npm_sha256, observe_only=args.observe_only,
                     recovery_pin=args.approved_auth_recovery_sha256)
    print(json.dumps(result, sort_keys=True))


if __name__ == '__main__':
    main()

"""Pinned request CLI for documentation activation, verification and release closeout."""
import argparse
import json
from pathlib import Path

from admission import decode, fields, pinned, require
from compatibility_manifest import check_pin
from activation import prepare_activation
from documentation_closeout import DeploymentEvidence, prepare_latest, promote_github, complete
from hosting_qualification import qualify
from site_evidence import verify_public_site
from release_page import load_revision

COMMANDS = ('prepare-activation', 'qualify-hosting', 'verify-numbered', 'verify-latest',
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


def execute(command, request_path, request_pin, approved_activation_pin=None):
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
    editorial = {'pageRevision'} if 'pageRevision' in value else set()
    require(not editorial or command in ('prepare-activation', 'promote-github-latest', 'closeout'),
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
            previous_activation=prior[0], previous_activation_pin=prior[1], **body_args))
    if command == 'qualify-hosting':
        return qualify(*reference(base, value['qualification']), value['productionSource'], path(base, value['output']))
    activation = reference(base, value['activation'])
    if command.startswith('verify-'):
        return verify_public_site(*reference(base, value['site']), *activation,
                                  command.removeprefix('verify-'), path(base, value['output']))
    numbered = deployment(base, value['numbered'])
    hosting = reference(base, value['hostingReport'])
    if command == 'prepare-latest':
        return prepare_latest(*activation, numbered, path(base, value['output']), *hosting)
    if command == 'promote-github-latest':
        check_pin(approved_activation_pin)
        require(approved_activation_pin == activation[1], 'Approval names another activation')
    operation = promote_github if command == 'promote-github-latest' else complete
    return checked(operation(*activation, numbered, deployment(base, value['latest']),
                     *reference(base, value['approval']), *reference(base, value['assets']),
                     path(base, value['journal']), *hosting, **body_args))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=COMMANDS)
    parser.add_argument('--request', type=Path, required=True)
    parser.add_argument('--request-sha256', required=True)
    parser.add_argument('--approved-activation-sha256')
    args = parser.parse_args(argv)
    result = execute(args.command, args.request, args.request_sha256, args.approved_activation_sha256)
    print(json.dumps(result, sort_keys=True))


if __name__ == '__main__':
    main()

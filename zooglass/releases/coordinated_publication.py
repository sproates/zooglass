"""Explicit coordinated release commands; latest pointers and website activation stay separate."""
import argparse
import json
from pathlib import Path

import npm_recovery
from admission import inspect_admission, pinned, decode, require
from browser_publication import BrowserRelease, preflight
from central_publication import publication, admission_record, verify_record
from release_assets import prepare_assets, verify_assets
from remote_consumer import verify_remote_report
from release_page import load_revision


def handoff_path(request, request_pin):
    value = decode(pinned(Path(request), request_pin))
    return (Path(request).parent / value['documentation']['handoff']['path']).resolve()


def context(request, request_pin, assets, assets_pin, journal, *, github=None, central=None):
    from github_publication import GitHubPublication
    admitted, publisher = publication(request, request_pin, journal, client=central)
    verify_record(journal, admission_record(admitted, request_pin, publisher))
    handoff = handoff_path(request, request_pin)
    verify_assets(admitted, handoff, assets, assets_pin)
    github_publisher = GitHubPublication(Path(assets), assets_pin, Path(journal) / 'github', client=github,
                                         browser=admitted.browser_directory is not None)
    return admitted, publisher, github_publisher


def prepare(request, request_pin, output):
    admitted = inspect_admission(request, request_pin)
    return prepare_assets(admitted, handoff_path(request, request_pin), output)


def draft(request, request_pin, assets, assets_pin, journal, approved_assets_pin, *, github=None, central=None):
    require(approved_assets_pin == assets_pin, 'Draft approval names another asset manifest')
    _, _, publisher = context(request, request_pin, assets, assets_pin, journal, github=github, central=central)
    return publisher.prepare_draft()


def promote_central(request, request_pin, assets, assets_pin, journal, *, approved_package_pin,
                    approved_bundle_pin, approved_deployment_id, staged_report, staged_report_pin, approved_plan_pin=None,
                    github=None, central=None):
    admitted, publisher, github_publisher = context(request, request_pin, assets, assets_pin, journal,
                                                  github=github, central=central)
    require(approved_package_pin == admitted.package_sha256, 'Promotion approval names another package')
    github_publisher.verify_draft()  # Fresh remote bytes, never a cached draft receipt.
    if admitted.browser_directory is not None:
        BrowserRelease.load(admitted, assets_pin, journal).before_central(approved_plan_pin)
    return publisher.promote(approved_bundle_pin, approved_deployment_id, Path(staged_report), staged_report_pin)


def publish_github(request, request_pin, assets, assets_pin, journal, *, approved_assets_pin,
                   public_central_report, public_central_report_pin, github=None, central=None):
    require(approved_assets_pin == assets_pin, 'Publication approval names another asset manifest')
    admitted, central_publisher, github_publisher = context(request, request_pin, assets, assets_pin, journal,
                                                   github=github, central=central)
    verify_remote_report(Path(public_central_report), public_central_report_pin,
                         central_publisher.manifest, None, 'published')
    require(central_publisher.status()['deploymentState'] == 'PUBLISHED', 'Central publication is not confirmed')
    if admitted.browser_directory is not None:
        browser = BrowserRelease.load(admitted, assets_pin, journal)
        return github_publisher.publish(registry_check=lambda draft:
                                        browser.confirm(public_central_report_pin, draft['releaseId']))
    return github_publisher.publish()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--request', type=Path, required=True)
    parser.add_argument('--request-sha256', required=True)
    commands = parser.add_subparsers(dest='command', required=True)
    prepare_cmd = commands.add_parser('prepare-assets')
    prepare_cmd.add_argument('--output', type=Path, required=True)
    for command in ('prepare-draft', 'verify-draft', 'promote-central', 'publish-github', 'verify-public-service',
                    'prepare-npm-plan', 'prepare-npm-publication', 'publish-npm', 'verify-public-browser'):
        child = commands.add_parser(command)
        child.add_argument('--assets', type=Path, required=True)
        child.add_argument('--assets-sha256', required=True)
        child.add_argument('--journal', type=Path, required=True)
        if command in ('prepare-draft', 'publish-github'):
            child.add_argument('--approved-assets-sha256', required=True)
        if command == 'prepare-npm-plan':
            child.add_argument('--account', required=True)
        if command == 'publish-npm':
            npm_recovery.add_options(child)
            child.add_argument('--approved-npm-sha256', required=True)
        if command == 'verify-public-browser':
            child.add_argument('--public-service', type=Path, required=True)
            child.add_argument('--public-service-sha256', required=True)
            child.add_argument('--output', type=Path, required=True)
        if command == 'promote-central':
            child.add_argument('--approved-npm-plan-sha256')
            for name in ('approved-package-sha256', 'approved-bundle-sha256', 'approved-deployment-id', 'staged-report-sha256'):
                child.add_argument('--' + name, required=True)
            child.add_argument('--staged-report', type=Path, required=True)
        if command in ('publish-github', 'prepare-npm-publication', 'publish-npm'):
            child.add_argument('--public-central-report', type=Path, required=True)
            child.add_argument('--public-central-report-sha256', required=True)
        if command == 'verify-public-service':
            child.add_argument('--output', type=Path, required=True)
            child.add_argument('--page-revision', type=Path)
            child.add_argument('--page-revision-sha256')
    args = parser.parse_args()
    if args.command == 'prepare-assets':
        result = {'assetsManifestSha256': prepare(args.request, args.request_sha256, args.output)}
    else:
        common = (args.request, args.request_sha256, args.assets, args.assets_sha256, args.journal)
        if args.command in ('prepare-npm-plan', 'prepare-npm-publication', 'publish-npm', 'verify-public-browser'):
            admitted, central, github = context(*common)
            require(admitted.browser_directory is not None, 'Expected a browser release')
            if args.command == 'prepare-npm-plan':
                result = preflight(admitted, args.assets_sha256, args.journal, args.account)
            elif args.command == 'verify-public-browser':
                import public_browser
                result = public_browser.qualify(admitted, handoff_path(args.request, args.request_sha256),
                    args.assets, args.assets_sha256, args.public_service, args.public_service_sha256, args.output)
            else:
                browser = BrowserRelease.load(admitted, args.assets_sha256, args.journal)
                result = browser.publish(central, github, args.public_central_report,
                    args.public_central_report_sha256, getattr(args, 'approved_npm_sha256', None),
                    observe_only=getattr(args, 'observe_only', False),
                    recovery_pin=getattr(args, 'approved_auth_recovery_sha256', None))
        elif args.command == 'prepare-draft':
            result = draft(*common, args.approved_assets_sha256)
        elif args.command == 'promote-central':
            result = promote_central(*common, approved_package_pin=args.approved_package_sha256,
                approved_bundle_pin=args.approved_bundle_sha256, approved_deployment_id=args.approved_deployment_id,
                approved_plan_pin=args.approved_npm_plan_sha256,
                staged_report=args.staged_report, staged_report_pin=args.staged_report_sha256)
        elif args.command == 'publish-github':
            result = publish_github(*common, approved_assets_pin=args.approved_assets_sha256,
                public_central_report=args.public_central_report,
                public_central_report_pin=args.public_central_report_sha256)
        elif args.command == 'verify-draft':
            result = context(*common)[2].verify_draft()
        else:
            from public_service import verify_public_service
            require((args.page_revision is None) == (args.page_revision_sha256 is None),
                    'Page revision and independent pin must be paired')
            revision = None if args.page_revision is None else load_revision(args.page_revision, args.page_revision_sha256)
            if revision is not None:
                revision.separate_outputs(args.output, args.journal)
            admitted = context(*common)[0]
            result = verify_public_service(admitted, handoff_path(args.request, args.request_sha256),
                                           args.assets, args.assets_sha256, args.output,
                                           body=None if revision is None else revision.current)
            if revision is not None: revision.recheck()
    print(json.dumps(result, sort_keys=True))


if __name__ == '__main__':
    main()

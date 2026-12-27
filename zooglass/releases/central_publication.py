"""Stage an admitted coordinated release through the existing Central publisher."""
import argparse
import json
import os
from pathlib import Path

from admission import inspect_admission, read, decode
from publish import Publication, _write_new


def publication(request, request_sha256, journal, *, client=None):
    """Revalidate all admission gates before constructing the credential-owning adapter."""
    admitted = inspect_admission(request, request_sha256)
    if 'browser' in admitted.summary and (admitted.summary.get('format') != 2
                                          or admitted.browser_directory is None):
        raise ValueError('Browser publication is not enabled')
    journal = Path(journal).resolve()
    for source in admitted.input_paths:
        source = Path(source).resolve()
        if journal.is_relative_to(source) or source.is_relative_to(journal):
            raise ValueError('Publication journal must be separate from admission inputs')
    instance = Publication(admitted.package / 'embedded', admitted.embedded_manifest_sha256,
                           admitted.keyring, admitted.fingerprint, journal / 'central', client=client)
    return admitted, instance


def admission_record(admitted, request_sha256, instance):
    return {'format': 1, 'purpose': 'coordinated-central-staging',
            'requestSha256': request_sha256, 'packageSha256': admitted.package_sha256,
            'bundleSha256': instance.manifest['bundleSha256'], 'admission': admitted.summary}


def verify_record(journal, record):
    if decode(read(Path(journal).resolve() / 'admission.json')) != record:
        raise ValueError('Publication journal belongs to another admission')


def stage(request, request_sha256, journal, approved_package_sha256, approved_bundle_sha256, *, client=None):
    admitted, instance = publication(request, request_sha256, journal, client=client)
    if approved_package_sha256 != admitted.package_sha256:
        raise ValueError('Staging approval names another combined package')
    if approved_bundle_sha256 != instance.manifest['bundleSha256']:
        raise ValueError('Staging approval names another embedded bundle')
    root = Path(journal).resolve()
    # Persist directory ancestry before recording an upload intent.
    for directory in reversed((root, *root.parents)):
        directory.mkdir(exist_ok=True)
        descriptor = os.open(directory.parent, os.O_RDONLY)
        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)
    record = admission_record(admitted, request_sha256, instance)
    path = root / 'admission.json'
    try:
        _write_new(path, record)
    except FileExistsError:
        verify_record(root, record)
    return instance.stage(approved_bundle_sha256)


def status(request, request_sha256, journal, *, client=None):
    admitted, instance = publication(request, request_sha256, journal, client=client)
    verify_record(journal, admission_record(admitted, request_sha256, instance))
    return instance.status()


def reconcile(request, request_sha256, journal, deployment_id, *, client=None):
    admitted, instance = publication(request, request_sha256, journal, client=client)
    verify_record(journal, admission_record(admitted, request_sha256, instance))
    return instance.reconcile(deployment_id)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--request', type=Path, required=True)
    parser.add_argument('--request-sha256', required=True)
    commands = parser.add_subparsers(dest='command', required=True)
    commands.add_parser('inspect-admission')
    for command in ('stage-central', 'status', 'reconcile-central'):
        child = commands.add_parser(command)
        child.add_argument('--journal', type=Path, required=True)
        if command == 'stage-central':
            child.add_argument('--approved-package-sha256', required=True)
            child.add_argument('--approved-bundle-sha256', required=True)
        elif command == 'reconcile-central':
            child.add_argument('--deployment-id', required=True)
    args = parser.parse_args()
    if args.command == 'inspect-admission':
        result = inspect_admission(args.request, args.request_sha256).summary
    elif args.command == 'stage-central':
        result = stage(args.request, args.request_sha256, args.journal,
                       args.approved_package_sha256, args.approved_bundle_sha256)
    elif args.command == 'status':
        result = status(args.request, args.request_sha256, args.journal)
    else:
        result = reconcile(args.request, args.request_sha256, args.journal, args.deployment_id)
    print(json.dumps(result, sort_keys=True))


if __name__ == '__main__':
    main()

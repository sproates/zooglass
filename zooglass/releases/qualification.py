"""Run local release qualification from prepared inputs; never build, fetch or publish."""
import argparse
import json
from pathlib import Path
import subprocess

from candidate import verify as verify_candidate
from compatibility import verify_compatibility
from compatibility_manifest import digest, inventory, write_json
from distribution import verify as verify_distribution
from published_baseline import RECORD, require_baseline
from service_checks import run_checks

SCOPE = 'local-service-and-published-embedded-compatibility'
PENDING = ['protected-deployment', 'postgresql-ha', 'remaining-operational-qualification',
           'signatures', 'staged-and-public-consumers', 'versioned-documentation', 'publication']
CHECKS = ['orders', 'sales', 'sales-restart', 'invalid-configuration', 'occupied-port', 'unusable-storage']


def bindings(root, prepared, prepared_sha256):
    value = verify_candidate(root / 'combined', root / 'first', root / 'second')
    files = verify_distribution(root / 'distribution', root / 'combined', root / 'first', root / 'second')
    record = require_baseline(prepared / 'baseline', value['version'])
    if digest(prepared / 'manifest.json') != prepared_sha256:
        raise ValueError('Compatibility preparation differs from independently retained pin')
    return {'version': value['version'], 'sourceCommit': value['source']['commit'],
            'combinedManifestSha256': digest(root / 'combined/manifest.json'),
            'distributionFiles': files, 'publishedRecordSha256': digest(RECORD),
            'baselineManifestSha256': record['baselineManifestSha256'],
            'preparedManifestSha256': prepared_sha256, 'tools': value['tools']}


def qualify(root, prepared, prepared_sha256, output):
    root, prepared, output = (Path(p).resolve() for p in (root, prepared, output))
    for source in (root, prepared):
        if output.is_relative_to(source) or source.is_relative_to(output):
            raise ValueError('Qualification output must be separate from frozen inputs')
    if output.exists():
        raise ValueError('Use a new qualification output directory')
    bound = bindings(root, prepared, prepared_sha256)
    output.mkdir(parents=True)
    report = {'format': 1, 'scope': SCOPE, 'releaseReady': False, 'pending': PENDING,
              'inputs': bound, 'status': 'failed', 'checks': []}
    phase = 'embedded-compatibility'
    try:
        compatibility = verify_compatibility(root / 'first', prepared,
                                              bound['baselineManifestSha256'], prepared_sha256)
        if not compatibility['publishedReleaseCompatibility']:
            raise ValueError('Published predecessor compatibility is required')
        report['embedded'] = compatibility
        phase = 'service-checks'
        report['node'] = subprocess.check_output(['node', '--version'], text=True).strip()
        if not report['node'].startswith('v26.'):
            raise ValueError('Local example qualification requires Node 26')
        report['checks'] = run_checks(root, output / 'logs')
        if report['checks'] != [{'name': name, 'status': 'passed'} for name in CHECKS]:
            raise ValueError('Local service checks are incomplete')
        if bindings(root, prepared, prepared_sha256) != bound:
            raise ValueError('Qualification inputs changed while checks ran')
        report['status'] = 'passed'
    except Exception as failure:
        report['failure'] = {'phase': phase, 'message': str(failure)}
        raise
    finally:
        report['logs'] = inventory(output / 'logs') if (output / 'logs').exists() else {}
        write_json(output / 'report.json', report)
    return report


def verify_report(directory, root, prepared, prepared_sha256, report_sha256):
    directory = Path(directory)
    if digest(directory / 'report.json') != report_sha256:
        raise ValueError('Qualification report differs from retained pin')
    report = json.loads((directory / 'report.json').read_text())
    if (report.get('format') != 1 or report.get('scope') != SCOPE
            or report.get('status') != 'passed' or report.get('releaseReady') is not False
            or report.get('pending') != PENDING
            or report.get('checks') != [{'name': name, 'status': 'passed'} for name in CHECKS]
            or report.get('inputs') != bindings(Path(root), Path(prepared), prepared_sha256)
            or report.get('logs') != inventory(directory / 'logs')):
        raise ValueError('Qualification report is incomplete or belongs to different inputs')
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--candidate', type=Path, required=True)
    parser.add_argument('--prepared', type=Path, required=True)
    parser.add_argument('--prepared-sha256', required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    qualify(args.candidate, args.prepared, args.prepared_sha256, args.output)
    print('Local qualification passed; other release gates remain pending')
    print('Report SHA-256: ' + digest(args.output / 'report.json'))


if __name__ == '__main__':
    main()

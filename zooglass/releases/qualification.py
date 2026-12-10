"""Run local release qualification from prepared inputs; never build, fetch or publish."""
import argparse
import json
from pathlib import Path
import re
import subprocess

from candidate import verify as verify_candidate
from compatibility import verify_compatibility
from compatibility_manifest import digest, inventory, verify_preparation, write_json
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
    embedded_sha256 = digest(root / 'first/manifest.json')
    preparation = verify_preparation(prepared, embedded_sha256,
                                     record['baselineManifestSha256'], prepared_sha256)
    if preparation['compiler'] != value['tools']['javac']:
        raise ValueError('Prepared compiler differs from candidate toolchain')
    return {'version': value['version'], 'sourceCommit': value['source']['commit'],
            'combinedManifestSha256': digest(root / 'combined/manifest.json'),
            'embeddedManifestSha256': embedded_sha256,
            'baseline': {'coordinates': {'groupId': 'io.zooglass', 'artifactId': 'zooglass-embedded',
                                         'version': '0.1.3'}, 'sourceCommit': record['sourceCommit']},
            'distributionFiles': files, 'publishedRecordSha256': digest(RECORD),
            'baselineManifestSha256': record['baselineManifestSha256'],
            'preparedManifestSha256': prepared_sha256, 'tools': value['tools']}


def validate_embedded(evidence, bound):
    # This first combined release admits exact 0.1.3 API compatibility only.
    # Future policies must be classified explicitly, not inferred from a passed label.
    probe = {'mode': 'reopen', 'assertionsPassed': True, 'baselineVersion': 7, 'finalVersion': 13}
    expected = {
        'format': 1, 'status': 'passed', 'qualification': 'published-release-baseline',
        'publishedReleaseCompatibility': True, 'javaRuntime': bound['tools']['java'],
        'baselineManifestSha256': bound['baselineManifestSha256'],
        'candidateManifestSha256': bound['embeddedManifestSha256'],
        'preparedManifestSha256': bound['preparedManifestSha256'],
        'baseline': bound['baseline'],
        'candidate': {'coordinates': {'groupId': 'io.zooglass', 'artifactId': 'zooglass-embedded',
                                      'version': bound['version']}, 'sourceCommit': bound['sourceCommit']},
        'apiPolicy': 'exact public signatures',
        'storePolicy': 'baseline-to-candidate only; reopen before retries and continued writes',
        'results': {'binary': probe, 'source': probe},
    }
    # Compare JSON types as well as values: an integer 1 is not boolean evidence.
    if json.dumps(evidence, sort_keys=True) != json.dumps(expected, sort_keys=True):
        raise ValueError('Incomplete or mismatched embedded compatibility evidence')


def validate_node(version):
    if not isinstance(version, str) or not re.fullmatch(r'v26\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)', version):
        raise ValueError('Local example qualification requires Node 26 version evidence')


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
        validate_embedded(compatibility, bound)
        report['embedded'] = compatibility
        phase = 'service-checks'
        report['node'] = subprocess.check_output(['node', '--version'], text=True, timeout=10).strip()
        validate_node(report['node'])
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


def validate_report(report, bound, logs):
    """Check report meaning against separately verified inputs and log inventory."""
    if (not isinstance(report, dict) or report.get('format') != 1 or report.get('scope') != SCOPE
            or report.get('status') != 'passed' or report.get('releaseReady') is not False
            or report.get('pending') != PENDING
            or report.get('checks') != [{'name': name, 'status': 'passed'} for name in CHECKS]
            or report.get('inputs') != bound
            or report.get('logs') != logs):
        raise ValueError('Qualification report is incomplete or belongs to different inputs')
    validate_embedded(report.get('embedded'), bound)
    validate_node(report.get('node'))
    return report


def verify_report(directory, root, prepared, prepared_sha256, report_sha256):
    directory = Path(directory)
    if digest(directory / 'report.json') != report_sha256:
        raise ValueError('Qualification report differs from retained pin')
    report = json.loads((directory / 'report.json').read_text())
    bound = bindings(Path(root), Path(prepared), prepared_sha256)
    return validate_report(report, bound, inventory(directory / 'logs'))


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

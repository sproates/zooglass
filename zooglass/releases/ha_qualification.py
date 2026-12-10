"""Run the fourteen existing HA cases once against a pinned release service and fault agent."""
import argparse
from pathlib import Path
import signal
import tempfile

from operational import command, interrupted
from operational_cleanup import cleanup
from operational_inputs import WORKBENCH, environment, harness_identity, require_images, verify
from compatibility_manifest import check_pin, digest, inventory, write_json
import ha_evidence

SCOPE = 'release-fourteen-ha-cases'
PENDING = ['coverage-matrix-admission', 'public-consumers', 'versioned-documentation', 'publication']
REPORT_FIELDS = {'format', 'scope', 'status', 'releaseReady', 'pending', 'inputs',
                 'preparedManifestSha256', 'harness', 'manifestSha256', 'cases', 'evidence'}
PUBLIC_FILES = {'manifest.json', 'logs/ha-cases.log'} | {
    'evidence/' + name for name in ha_evidence.public_files()}


def capture_harness(env, prepared, bound):
    identity = ha_evidence.verify_preparation(env)
    if (identity.get('service') != {'path': str(prepared / 'service.jar'), 'sha256': bound['serviceSha256']}
            or identity.get('head') != bound['sourceCommit'] or not identity.get('faultAgent')):
        raise ValueError('HA preparation does not bind the candidate source, service and required agent')
    harness = harness_identity()
    if harness['haPreparation'] != identity:
        raise ValueError('HA preparation changed during capture')
    harness['caseAuditorSha256'] = digest(ha_evidence.AUDIT_SOURCE)
    return harness


def qualify(candidate, prepared, prepared_pin, output):
    candidate, prepared, output = (Path(path).resolve() for path in (candidate, prepared, output))
    for source in (candidate, prepared, WORKBENCH):
        if output.is_relative_to(source) or source.is_relative_to(output):
            raise ValueError('HA report must be separate from candidate and harness inputs')
    bound = verify(prepared, prepared_pin, candidate)
    env = environment(prepared, bound)
    harness = capture_harness(env, prepared, bound)
    manifest = ha_evidence.load_manifest()
    require_images(harness['haPreparation'])
    output.mkdir(parents=True, exist_ok=False)
    (output / 'logs').mkdir()
    write_json(output / 'manifest.json', manifest)
    report = {'format': 1, 'scope': SCOPE, 'status': 'failed', 'releaseReady': False,
              'pending': PENDING, 'inputs': bound, 'preparedManifestSha256': prepared_pin,
              'harness': harness, 'manifestSha256': digest(output / 'manifest.json'), 'cases': []}
    phase = 'ha-cases'
    try:
        private = Path(tempfile.mkdtemp(prefix='zg-release-ha-', dir=output.parent))
        source = private / 'cases'
        try:
            try:
                command(['node', str(WORKBENCH / 'dist/ha-cases/run.js'), '--output', str(source)],
                        output / 'logs/ha-cases.log', env, 14 * 180 + 180)
            finally:
                ha_evidence.retain(source, output / 'evidence')
            phase = 'ha-evidence'
            report['cases'] = ha_evidence.validate(output / 'evidence', harness['haPreparation'], manifest)
        finally:
            try:
                cleanup(private, output.parent, harness['haPreparation']['images']['postgres'],
                        fixture_paths=[f'cases/{name}/fixture' for name in ha_evidence.CASE_DIRECTORIES])
            except Exception:
                phase = 'cleanup'
                raise
        phase = 'input-recheck'
        if (verify(prepared, prepared_pin, candidate) != bound
                or capture_harness(env, prepared, bound) != harness
                or ha_evidence.load_manifest() != manifest):
            raise ValueError('HA qualification inputs changed during execution')
        if set(inventory(output, {'report.json'})) != PUBLIC_FILES:
            raise ValueError('Unexpected release HA evidence inventory')
        report['status'] = 'passed'
    except Exception as failure:
        report['failure'] = {'phase': phase, 'kind': type(failure).__name__}
        raise
    finally:
        report['evidence'] = inventory(output, {'report.json'})
        write_json(output / 'report.json', report)
    return report


def verify_report(output, report_pin, candidate, prepared, prepared_pin):
    output, candidate, prepared = (Path(path).resolve() for path in (output, candidate, prepared))
    check_pin(report_pin)
    if digest(output / 'report.json') != report_pin:
        raise ValueError('Release HA report differs from retained pin')
    report = ha_evidence.audit.decode(ha_evidence.audit.regular_bytes(output / 'report.json'))
    bound = verify(prepared, prepared_pin, candidate)
    harness = capture_harness(environment(prepared, bound), prepared, bound)
    manifest = ha_evidence.load_manifest()
    retained = ha_evidence.audit.decode(ha_evidence.audit.regular_bytes(output / 'manifest.json'))
    evidence = inventory(output, {'report.json'})
    if (not isinstance(report, dict) or set(report) != REPORT_FIELDS
            or type(report['format']) is not int or report['format'] != 1
            or report['scope'] != SCOPE or report['status'] != 'passed'
            or report['releaseReady'] is not False or report['pending'] != PENDING
            or report['inputs'] != bound or report['preparedManifestSha256'] != prepared_pin
            or report['harness'] != harness or retained != manifest
            or report['manifestSha256'] != digest(output / 'manifest.json')
            or set(evidence) != PUBLIC_FILES or report['evidence'] != evidence):
        raise ValueError('Incomplete, changed or mismatched release HA evidence')
    cases = ha_evidence.validate(output / 'evidence', harness['haPreparation'], manifest)
    if report['cases'] != cases:
        raise ValueError('Release HA case summaries differ from retained observations')
    return report


if __name__ == '__main__':
    signal.signal(signal.SIGINT, interrupted)
    signal.signal(signal.SIGTERM, interrupted)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--candidate', type=Path, required=True)
    parser.add_argument('--prepared', type=Path, required=True)
    parser.add_argument('--prepared-sha256', required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    qualify(args.candidate, args.prepared, args.prepared_sha256, args.output)
    pin = digest(args.output / 'report.json')
    verify_report(args.output, pin, args.candidate, args.prepared, args.prepared_sha256)
    print('Fourteen release HA cases passed once; other release gates remain pending')
    print('Report SHA-256: ' + pin)

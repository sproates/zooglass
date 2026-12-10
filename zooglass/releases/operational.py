"""Qualify selected deployment behaviours on prepared release bytes; never build."""
import argparse
import json
import os
import re
import signal
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from operational_cleanup import cleanup as cleanup_private
from operational_inputs import ROOT, WORKBENCH, environment, harness_identity, require_images, verify
from compatibility_manifest import check_pin, digest, inventory, write_json

CHECKS = ['protected-access', 'postgresql-client', 'orderly-ha-handover']
PENDING = ['remaining-ha-fault-cases', 'browser-rendering', 'kafka-rabbitmq-release-examples',
           'remaining-operational-profile-coverage', 'signatures-and-public-consumers',
           'versioned-documentation', 'publication']
SCOPE = 'selected-release-operational-checks'


def command(arguments, log, env, timeout, *, cwd=ROOT):
    with log.open('wb') as stream:
        with subprocess.Popen(arguments, cwd=cwd, env=env, stdout=stream,
                              stderr=subprocess.STDOUT, start_new_session=True) as process:
            try:
                code = process.wait(timeout=timeout)
                if code:
                    raise subprocess.CalledProcessError(code, arguments)
            except BaseException:
                # The leader may already have exited while descendants remain.
                try:
                    os.killpg(process.pid, signal.SIGTERM)
                except ProcessLookupError:
                    pass
                try:
                    process.wait(timeout=30)
                except subprocess.TimeoutExpired:
                    pass
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                process.wait(timeout=10)
                raise


def validate_handover(directory, service_sha, identity):
    report = json.loads((directory / 'report.json').read_text())
    results = report.get('results', [])
    if (report.get('format') != 1 or report.get('purpose') != 'bounded-real-fault-harness'
            or report.get('qualification') is not False or report.get('status') != 'passed'
            or report.get('variation') != 'normal' or report.get('pauseMillis') != 0
            or report.get('identity') != identity or report.get('identityAfter') != identity
            or report.get('identityFailure') is not None
            or identity.get('service', {}).get('sha256') != service_sha
            or len(results) != 1):
        raise ValueError('Incomplete handover identity or cleanup evidence')
    result = results[0]
    if (result.get('id') != 2 or result.get('name') != 'orderly-handover'
            or result.get('status') != 'passed' or result.get('phase') != 'complete'
            or result.get('cleanup') != 'verified-absent' or result.get('failures') != []
            or result.get('observationsPath') != 'case-02-orderly-handover/observations.jsonl'
            or type(result.get('durationMillis')) is not int or result['durationMillis'] < 0):
        raise ValueError('Incomplete handover result or cleanup evidence')
    raw = (directory / 'observations.jsonl').read_bytes()
    if len(raw) > 16 * 1024 * 1024 or not raw.endswith(b'\n') or digest(directory / 'observations.jsonl') != result.get('observationsSha256'):
        raise ValueError('Handover observations differ')
    observations = [json.loads(line) for line in raw.splitlines()]
    if (type(result.get('observations')) is not int or result['observations'] != len(observations)
            or [item.get('sequence') for item in observations] != [str(i) for i in range(1, len(observations) + 1)]
            or [item.get('name') for item in observations] != ['receipt', 'takeover', 'receipt', 'snapshot']):
        raise ValueError('Incomplete handover observations')
    marker = (directory / 'cleanup-verified.txt').read_text()
    if not re.fullmatch(r'Owned containers and network absent: [0-9a-f]{12}\n', marker):
        raise ValueError('Invalid handover cleanup marker')
    return report


def retain_handover(source, output):
    # Preserve available diagnostics even on setup/cleanup failure, but never copy
    # a fixture tree or follow a symlink into private credential material.
    files = {'report.json': 'report.json',
             'case-02-orderly-handover/observations.jsonl': 'observations.jsonl',
             'case-02-orderly-handover/fixture/cleanup-verified.txt': 'cleanup-verified.txt'}
    for relative, name in files.items():
        path = source / relative
        if any(parent.is_symlink() for parent in (path, *path.parents) if parent == source or source in parent.parents):
            raise ValueError('Unsafe handover evidence path')
        if not path.exists():
            continue
        if not path.is_file() or path.stat().st_size > 16 * 1024 * 1024:
            raise ValueError('Invalid or oversized handover evidence')
        output.mkdir(exist_ok=True)
        shutil.copyfile(path, output / name)


def qualify(candidate, prepared, prepared_pin, output):
    candidate, prepared, output = (Path(p).resolve() for p in (candidate, prepared, output))
    for source in (candidate, prepared, WORKBENCH / 'src', WORKBENCH / 'dist'):
        if output.is_relative_to(source) or source.is_relative_to(output):
            raise ValueError('Operational output must be separate from inputs')
    bound = verify(prepared, prepared_pin, candidate)
    harness = harness_identity()
    env = environment(prepared, bound)
    require_images(harness['haPreparation'])
    output.mkdir(parents=True, exist_ok=False)
    logs = output / 'logs'; logs.mkdir()
    report = {'format': 1, 'scope': SCOPE, 'releaseReady': False, 'pending': PENDING,
              'inputs': bound, 'preparedManifestSha256': prepared_pin,
              'harness': harness, 'status': 'failed', 'checks': []}
    phase = CHECKS[0]
    try:
        command(['node', '--import', str(WORKBENCH / 'node_modules/tsx/dist/loader.mjs'),
                 '--test', str(WORKBENCH / 'test/release/protected-service.test.ts')],
                logs / (phase + '.log'), env, 120)
        report['checks'].append({'name': phase, 'status': 'passed'})
        phase = CHECKS[1]
        command([sys.executable, str(ROOT / 'zooglass/scripts/test-postgresql.py'),
                 '--node-client', '--service-jar', str(prepared / 'service.jar'),
                 '--service-sha256', bound['serviceSha256']], logs / (phase + '.log'), env, 420)
        report['checks'].append({'name': phase, 'status': 'passed'})
        phase = CHECKS[2]
        # Use an owned sibling on the caller's workspace volume: macOS private
        # temp paths are not necessarily shared with the Docker Desktop daemon.
        temporary = Path(tempfile.mkdtemp(prefix='zg-release-ha-', dir=output.parent))
        private = temporary / 'handover'
        try:
            try:
                command(['node', str(WORKBENCH / 'dist/ha-cases/run.js'), '--case', '2',
                         '--output', str(private)], logs / (phase + '.log'), env, 240)
            finally:
                retain_handover(private, output / 'handover')
            validate_handover(output / 'handover', bound['serviceSha256'], harness['haPreparation'])
        finally:
            cleanup_private(temporary, output.parent, harness['haPreparation'].get('images', {}).get('postgres', ''))
        report['checks'].append({'name': phase, 'status': 'passed'})
        phase = 'input-recheck'
        if verify(prepared, prepared_pin, candidate) != bound or harness_identity() != harness:
            raise ValueError('Operational inputs or harness changed during checks')
        report['status'] = 'passed'
    except Exception as failure:
        report['failure'] = {'phase': phase, 'kind': type(failure).__name__}
        raise
    finally:
        report['evidence'] = inventory(output, {'report.json'})
        write_json(output / 'report.json', report)
    return report


def verify_report(output, report_pin, candidate, prepared, prepared_pin):
    check_pin(report_pin)
    if digest(output / 'report.json') != report_pin:
        raise ValueError('Operational report differs from retained pin')
    report = json.loads((output / 'report.json').read_text())
    expected_files = {'logs/' + name + '.log' for name in CHECKS} | {
        'handover/report.json', 'handover/observations.jsonl', 'handover/cleanup-verified.txt'}
    evidence = inventory(output, {'report.json'})
    if (not isinstance(report, dict) or set(evidence) != expected_files or report.get('format') != 1 or report.get('scope') != SCOPE
            or report.get('status') != 'passed' or report.get('releaseReady') is not False
            or report.get('pending') != PENDING
            or report.get('checks') != [{'name': name, 'status': 'passed'} for name in CHECKS]
            or report.get('inputs') != verify(prepared, prepared_pin, candidate)
            or report.get('preparedManifestSha256') != prepared_pin
            or report.get('harness') != harness_identity()
            or report.get('evidence') != evidence):
        raise ValueError('Incomplete, changed or mismatched operational evidence')
    validate_handover(output / 'handover', report['inputs']['serviceSha256'], report['harness']['haPreparation'])
    return report


def interrupted(signum, _frame):
    raise InterruptedError('Operational qualification interrupted')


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
    report_pin = digest(args.output / 'report.json')
    verify_report(args.output, report_pin, args.candidate, args.prepared, args.prepared_sha256)
    print('Selected operational checks passed; remaining release gates remain pending')
    print('Report SHA-256: ' + report_pin)

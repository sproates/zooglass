"""Run two existing examples against extracted release bytes; never prepare or build."""
import argparse
import json
import re
from pathlib import Path
import shutil
import tempfile

from example_inputs import WORKBENCH, harness_identity, require_images
from operational_inputs import verify, environment
from operational import command
from compatibility_manifest import check_pin, digest, inventory, write_json

CHECKS = {'mixed-orders': 'test/adapters/mixed-orders.test.ts',
          'order-browser': 'test/release/order-browser.test.ts'}
TEST_COUNTS = {'mixed-orders': 1, 'order-browser': 2}
TEST_NAMES = {
    'mixed-orders': ['Kafka orders and RabbitMQ payments recover independently into one view'],
    'order-browser': ['Order browser honours the explicitly selected service directory',
                      'extracted release JAR drives real Order Chromium baseline and live DOM updates'],
}
SCOPE = 'release-browser-and-adapter-examples'
PENDING = ['remaining-ha-release-byte-admission', 'public-consumers',
           'versioned-documentation', 'publication']


def verify_test_log(path, name):
    verify_tap(path, TEST_NAMES[name])


def verify_tap(path, names):
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 16 * 1024 * 1024:
        raise ValueError('Missing, unsafe or oversized example test log')
    raw = path.read_text()
    observed = {}
    for key, count in re.findall(r'^# (tests|pass|fail|cancelled|skipped|todo) (\d+)$', raw, re.MULTILINE):
        if key in observed:
            raise ValueError('Duplicate example test summary')
        observed[key] = int(count)
    expected = {'tests': len(names), 'pass': len(names),
                'fail': 0, 'cancelled': 0, 'skipped': 0, 'todo': 0}
    if observed != expected:
        raise ValueError('Example did not execute every required test')
    results = re.findall(r'^(?:not )?ok .*$', raw, re.MULTILINE)
    required = [f'ok {index} - {title}' for index, title in enumerate(names, 1)]
    if (results != required or re.findall(r'^1\.\..*$', raw, re.MULTILINE) != [f'1..{len(names)}']
            or re.findall(r'^TAP version .*$', raw, re.MULTILINE) != ['TAP version 13']
            or re.search(r'^Bail out!', raw, re.MULTILINE)):
        raise ValueError('Example TAP results do not match the required tests')


def evidence_inventory(output):
    evidence = inventory(output / 'logs')
    expected = {name + '.log' for name in CHECKS}
    if (set(evidence) != expected
            or set(inventory(output, {'report.json'})) != {'logs/' + name for name in expected}):
        raise ValueError('Unexpected example evidence inventory')
    return evidence


def qualify(candidate, prepared, prepared_pin, output):
    candidate, prepared, output = (Path(path).resolve() for path in (candidate, prepared, output))
    for source in (candidate, prepared, WORKBENCH):
        if output.is_relative_to(source) or source.is_relative_to(output):
            raise ValueError('Example report must be separate from candidate and harness inputs')
    bound = verify(prepared, prepared_pin, candidate)
    harness = harness_identity()
    require_images(harness['images'])
    env = environment(prepared, bound)
    output.mkdir(parents=True, exist_ok=False)
    logs = output / 'logs'; logs.mkdir()
    report = {'format': 1, 'scope': SCOPE, 'status': 'failed', 'releaseReady': False,
              'pending': PENDING, 'inputs': bound, 'preparedManifestSha256': prepared_pin,
              'harness': harness, 'checks': []}
    phase = 'service-copy'
    try:
        with tempfile.TemporaryDirectory(prefix='zg-release-examples-', dir=output.parent) as temporary:
            service = Path(temporary)
            (service / 'target').mkdir()
            copied = service / 'target/zooglass.jar'
            shutil.copyfile(prepared / 'service.jar', copied)
            if digest(copied) != bound['serviceSha256']:
                raise ValueError('Executed service copy differs from prepared candidate')
            env['ZOOGLASS_PREPARED_SERVICE'] = str(service)
            for phase, test in CHECKS.items():
                command(['node', '--import', 'tsx', '--test', '--test-reporter=tap', test], logs / (phase + '.log'),
                        env, 300, cwd=WORKBENCH)
                verify_test_log(logs / (phase + '.log'), phase)
                if digest(copied) != bound['serviceSha256']:
                    raise ValueError('Executed service copy changed')
                report['checks'].append({'name': phase, 'status': 'passed'})
        phase = 'input-recheck'
        if verify(prepared, prepared_pin, candidate) != bound or harness_identity() != harness:
            raise ValueError('Example inputs changed during qualification')
        phase = 'evidence-check'
        evidence_inventory(output)
        report['status'] = 'passed'
    except Exception as failure:
        report['failure'] = {'phase': phase, 'kind': type(failure).__name__}
        raise
    finally:
        report['evidence'] = inventory(logs)
        write_json(output / 'report.json', report)
    return report


def verify_report(output, report_pin, candidate, prepared, prepared_pin):
    output = Path(output)
    check_pin(report_pin)
    if digest(output / 'report.json') != report_pin:
        raise ValueError('Example report differs from retained pin')
    report = json.loads((output / 'report.json').read_text())
    evidence = evidence_inventory(output)
    fields = {'format', 'scope', 'status', 'releaseReady', 'pending', 'inputs',
              'preparedManifestSha256', 'harness', 'checks', 'evidence'}
    if (not isinstance(report, dict) or set(report) != fields
            or type(report.get('format')) is not int or report.get('format') != 1 or report.get('scope') != SCOPE
            or report.get('status') != 'passed' or report.get('releaseReady') is not False
            or report.get('pending') != PENDING
            or report.get('evidence') != evidence
            or report.get('checks') != [{'name': name, 'status': 'passed'} for name in CHECKS]
            or report.get('inputs') != verify(prepared, prepared_pin, candidate)
            or report.get('preparedManifestSha256') != prepared_pin
            or report.get('harness') != harness_identity()):
        raise ValueError('Incomplete, changed or mismatched example evidence')
    for name in CHECKS:
        verify_test_log(output / 'logs' / (name + '.log'), name)
    return report


if __name__ == '__main__':
    import signal
    from operational import interrupted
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
    print('Release browser and mixed adapter examples passed; other gates remain pending')
    print('Report SHA-256: ' + pin)

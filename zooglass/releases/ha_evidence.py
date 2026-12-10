"""Finite release HA evidence. Reuse the existing offline case auditor, not its 28-run campaign."""
import importlib.util
from pathlib import Path
import re
import subprocess

from operational_inputs import ROOT, WORKBENCH
from compatibility_manifest import inventory
from operational_cleanup import ordinary_path

CASE_NAMES = (
    'simultaneous-acquisition', 'orderly-handover', 'termination-before-commit',
    'commit-with-lost-receipt', 'acknowledged-work-survives', 'reachable-former-owner',
    'write-and-output-boundaries', 'paused-lock-holder', 'state-strategy-recovery',
    'retention-and-binding-refusals', 'protected-reconnect', 'backend-recovery-and-cancellation',
    'stable-origin-open', 'stable-origin-protected',
)
CASE_DIRECTORIES = tuple(f'case-{i:02d}-{name}' for i, name in enumerate(CASE_NAMES, 1))
AUDIT_SOURCE = ROOT / 'workbench/scripts/audit-ha-qualification.py'
spec = importlib.util.spec_from_file_location('release_ha_case_audit', AUDIT_SOURCE)
audit = importlib.util.module_from_spec(spec)
spec.loader.exec_module(audit)


def check_manifest(manifest):
    audit.check_manifest(manifest)
    if ([case['name'] for case in manifest] != list(CASE_NAMES)
            or any(case['timeoutMillis'] != 180000 for case in manifest)):
        raise ValueError('Release HA requires the fourteen unchanged authored cases')


def load_manifest():
    script = """import {faultCases, validateManifest} from './dist/ha-cases/manifest.js';
validateManifest(); process.stdout.write(JSON.stringify(faultCases));"""
    manifest = audit.decode(subprocess.check_output(
        ['node', '--input-type=module', '-e', script], cwd=WORKBENCH, timeout=30))
    check_manifest(manifest)
    return manifest


def verify_preparation(env):
    script = """import {verifyPreparation} from './dist/ha-cases/prepared.js';
process.stdout.write(JSON.stringify(await verifyPreparation(true)));"""
    return audit.decode(subprocess.check_output(
        ['node', '--input-type=module', '-e', script], cwd=WORKBENCH, env=env, timeout=90))


def public_files():
    return {'report.json'} | {f'{case}/{name}' for case in CASE_DIRECTORIES
                             for name in ('observations.jsonl', 'cleanup-verified.txt')}


def retain(source, destination):
    """Copy a fixed allowlist without discovering or traversing private fixture trees."""
    source, destination = Path(source), Path(destination)
    for name in sorted(public_files()):
        original = name.replace('/cleanup-verified.txt', '/fixture/cleanup-verified.txt')
        path = source / original
        ordinary_path(path, source)
        if not path.exists():
            continue
        raw = audit.regular_bytes(path)
        target = destination / name
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open('xb') as stream:
            stream.write(raw)


def validate(directory, identity, manifest):
    check_manifest(manifest)
    if set(inventory(directory)) != public_files():
        raise ValueError('Incomplete or unexpected public HA evidence inventory')
    actual_identity, summary = audit.audit_run(directory, 'normal', manifest)
    report = audit.decode(audit.regular_bytes(directory / 'report.json'))
    if (type(report.get('format')) is not int or report.get('qualification') is not False
            or actual_identity != identity or report.get('identityAfter') != identity
            or report.get('identityFailure') is not None):
        raise ValueError('HA identity changed or the run is not an ordinary complete harness check')
    owners = set()
    for name in CASE_DIRECTORIES:
        marker = audit.regular_bytes(directory / name / 'cleanup-verified.txt').decode('utf-8')
        lines = marker.splitlines(keepends=True)
        # Case 12 checks cancellation cleanup itself, then the runner checks again.
        if not 1 <= len(lines) <= 4 or len(set(lines)) != 1:
            raise ValueError('Invalid or inconsistent HA cleanup records')
        match = re.fullmatch(r'Owned containers and network absent: ([0-9a-f]{12})\n', lines[0])
        if not match or match[1] in owners:
            raise ValueError('Missing or reused HA fixture cleanup identity')
        owners.add(match[1])
    return summary['cases']

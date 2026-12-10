"""Finite release HA evidence and orchestration boundaries; no Docker, builds or JVMs."""
from copy import deepcopy
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

import ha_qualification as qualification
import ha_evidence as evidence
from compatibility_manifest import digest, inventory, write_json

MANIFEST = [{'id': i, 'name': name, 'timeoutMillis': 180000,
             'configuration': {'literal': i}} for i, name in enumerate(evidence.CASE_NAMES, 1)]
IDENTITY = {'head': 'a' * 40, 'service': {'sha256': 'b' * 64},
            'faultAgent': {'sha256': 'c' * 64}, 'images': {'postgres': 'prepared-image'}}


def write_cases(root, identity=IDENTITY, *, private=False):
    root.mkdir(parents=True)
    results = []
    for case in MANIFEST:
        case_id, name = case['id'], case['name']
        directory = root / f'case-{case_id:02d}-{name}'
        directory.mkdir()
        names = ['takeover'] if case_id in (2, 4, 5, 9, 10, 12, 13, 14) else []
        if case_id in (13, 14): names.append('stable-origin-failover')
        observations = [{'sequence': '1', 'name': 'checked', 'data': {'value': '1'}}]
        for name in names:
            observations.append({'sequence': str(len(observations) + 1), 'name': name, 'data': {
                'timingBoundary': 'termination-request-to-successor-readiness' if name == 'takeover'
                else 'termination-request-to-harness-confirmed-client-baseline', 'elapsedMillis': '5'}})
        path = directory / 'observations.jsonl'
        path.write_text(''.join(json.dumps(item) + '\n' for item in observations))
        marker_parent = directory / 'fixture' if private else directory
        marker_parent.mkdir(exist_ok=True)
        (marker_parent / 'cleanup-verified.txt').write_text(
            f'Owned containers and network absent: {case_id:012x}\n' * (2 if case_id == 12 else 1))
        if private: (marker_parent / 'credentials.json').write_text('must never be retained')
        results.append({'id': case_id, 'name': case['name'], 'status': 'passed', 'phase': 'complete',
                        'failures': [], 'cleanup': 'verified-absent', 'durationMillis': 10,
                        'observationsPath': str(path.relative_to(root)),
                        'observationsSha256': digest(path), 'observations': len(observations)})
    report = {'format': 1, 'purpose': 'bounded-real-fault-harness', 'qualification': False,
              'status': 'passed', 'variation': 'normal', 'pauseMillis': 0, 'manifest': MANIFEST,
              'identity': identity, 'identityAfter': identity, 'identityFailure': None, 'results': results}
    write_json(root / 'report.json', report)
    return report


class EvidenceTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.directory = self.root / 'evidence'
        self.report = write_cases(self.directory)

    def validate(self):
        return evidence.validate(self.directory, IDENTITY, MANIFEST)

    def test_fourteen_cases_and_repeated_cancellation_cleanup_are_accepted(self):
        cases = self.validate()
        self.assertEqual(list(range(1, 15)), [case['id'] for case in cases])
        self.assertEqual(2, len(cases[13]['observedRecoveryTimings']))

    def test_case_identity_normal_variation_and_before_after_binding(self):
        mutations = [lambda r: r['results'].pop(),
                     lambda r: r['results'][0].update(id=2),
                     lambda r: r['results'][0].update(name='invented'),
                     lambda r: r.update(variation='extra-process-pauses'),
                     lambda r: r.update(identityAfter={}),
                     lambda r: r.update(identityFailure='changed'),
                     lambda r: r['manifest'][0]['configuration'].update(literal=99),
                     lambda r: r['results'][0].update(observationsPath='../private')]
        for mutate in mutations:
            with self.subTest(mutation=mutate):
                changed = deepcopy(self.report); mutate(changed)
                write_json(self.directory / 'report.json', changed)
                with self.assertRaises(ValueError): self.validate()

    def test_counts_hashes_and_semantics_reject_rehashed_raw_tampering(self):
        path = self.directory / self.report['results'][1]['observationsPath']
        original = path.read_text()
        for change in ('hash-only', 'sequence', 'timing', 'count'):
            with self.subTest(change=change):
                changed = deepcopy(self.report)
                rows = [json.loads(line) for line in original.splitlines()]
                if change == 'sequence': rows[0]['sequence'] = '2'
                elif change == 'timing': rows[1]['data']['elapsedMillis'] = '11'
                else: rows.append({'sequence': '3', 'name': 'extra-process-pause',
                                   'data': {'millis': '75', 'processes': '1'}})
                path.write_text(''.join(json.dumps(row) + '\n' for row in rows))
                if change != 'hash-only': changed['results'][1]['observationsSha256'] = digest(path)
                if change != 'count': changed['results'][1]['observations'] = len(rows)
                write_json(self.directory / 'report.json', changed)
                with self.assertRaises(ValueError): self.validate()

    def test_cleanup_identity_and_closed_inventory(self):
        marker = self.directory / evidence.CASE_DIRECTORIES[1] / 'cleanup-verified.txt'
        marker.write_text('Owned containers and network absent: 000000000001\n')
        with self.assertRaisesRegex(ValueError, 'reused'): self.validate()
        marker.write_text('not verified\n')
        with self.assertRaises(ValueError): self.validate()
        (self.directory / 'credentials.json').write_text('private')
        with self.assertRaisesRegex(ValueError, 'inventory'): self.validate()

    def test_retention_is_fixed_allowlist_and_rejects_symlink_paths(self):
        source = self.root / 'private'; write_cases(source, private=True)
        target = self.root / 'retained'; evidence.retain(source, target)
        self.assertEqual(set(inventory(target)), evidence.public_files())
        evidence.validate(target, IDENTITY, MANIFEST)
        path = source / evidence.CASE_DIRECTORIES[0] / 'observations.jsonl'
        path.unlink(); path.symlink_to(target / evidence.CASE_DIRECTORIES[0] / 'observations.jsonl')
        with self.assertRaisesRegex(ValueError, 'symlink'): evidence.retain(source, self.root / 'other')

    def test_canonical_names_and_timeouts_cannot_be_redefined(self):
        changed = deepcopy(MANIFEST); changed[0]['name'] = 'other'
        with self.assertRaises(ValueError): evidence.check_manifest(changed)
        changed = deepcopy(MANIFEST); changed[0]['timeoutMillis'] = 1
        with self.assertRaises(ValueError): evidence.check_manifest(changed)


class PreparationTests(unittest.TestCase):
    def test_actual_verification_requires_agent_and_candidate_identity(self):
        prepared = Path('/prepared')
        bound = {'serviceSha256': 'b' * 64, 'sourceCommit': 'a' * 40}
        identity = deepcopy(IDENTITY)
        identity['service']['path'] = '/prepared/service.jar'
        with patch.object(evidence, 'verify_preparation', return_value=identity), \
                patch.object(qualification, 'harness_identity', return_value={'haPreparation': identity}):
            captured = qualification.capture_harness({}, prepared, bound)
            self.assertEqual(captured['caseAuditorSha256'], digest(evidence.AUDIT_SOURCE))
            for field, value in (('head', 'd' * 40), ('faultAgent', None),
                                 ('service', {'path': '/snapshot.jar', 'sha256': 'b' * 64})):
                changed = deepcopy(identity); changed[field] = value
                with patch.object(evidence, 'verify_preparation', return_value=changed), \
                        self.assertRaisesRegex(ValueError, 'required agent'):
                    qualification.capture_harness({}, prepared, bound)
            with patch.object(qualification, 'harness_identity', return_value={'haPreparation': {}}), \
                    self.assertRaisesRegex(ValueError, 'changed during capture'):
                qualification.capture_harness({}, prepared, bound)

    def test_preparation_is_executed_not_just_read_and_manifest_is_checked(self):
        with patch.object(evidence.subprocess, 'check_output', return_value=json.dumps(IDENTITY).encode()) as run:
            self.assertEqual(evidence.verify_preparation({'CANDIDATE': 'pin'}), IDENTITY)
            self.assertIn('await verifyPreparation(true)', run.call_args.args[0][-1])
            self.assertEqual(run.call_args.kwargs['env'], {'CANDIDATE': 'pin'})
        changed = deepcopy(MANIFEST); changed[0]['name'] = 'silently-redefined'
        with patch.object(evidence.subprocess, 'check_output', return_value=json.dumps(changed).encode()), \
                self.assertRaisesRegex(ValueError, 'unchanged authored'):
            evidence.load_manifest()


class RunnerTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.output = self.root / 'output'; self.prepared = self.root / 'prepared'
        self.bound = {'serviceSha256': 'b' * 64}
        self.harness = {'haPreparation': IDENTITY}
        self.enterContext(patch.object(qualification, 'WORKBENCH', self.root / 'workbench'))
        self.enterContext(patch.object(qualification, 'verify', return_value=self.bound))
        self.enterContext(patch.object(qualification, 'environment', return_value={}))
        self.capture = self.enterContext(patch.object(qualification, 'capture_harness', return_value=self.harness))
        self.enterContext(patch.object(evidence, 'load_manifest', return_value=MANIFEST))
        self.enterContext(patch.object(qualification, 'require_images'))
        self.run = self.enterContext(patch.object(qualification, 'command', side_effect=self.command))
        self.clean = self.enterContext(patch.object(qualification, 'cleanup', side_effect=self.cleanup))
        self.command_failure = False

    def command(self, args, log, env, timeout):
        self.assertEqual(args[:2], ['node', str(self.root / 'workbench/dist/ha-cases/run.js')])
        self.assertEqual(args[2], '--output'); self.assertEqual(len(args), 4)
        self.assertEqual(timeout, 2700)
        write_cases(Path(args[3]), private=True)
        log.write_text('bounded harness log\n')
        if self.command_failure: raise RuntimeError('scenario failed')

    def cleanup(self, private, parent, image, *, fixture_paths):
        self.assertEqual(fixture_paths, [f'cases/{case}/fixture' for case in evidence.CASE_DIRECTORIES])
        shutil.rmtree(private)

    def qualify(self):
        return qualification.qualify(self.root / 'candidate', self.prepared, 'd' * 64, self.output)

    def verify(self):
        return qualification.verify_report(self.output, digest(self.output / 'report.json'),
                                           self.root / 'candidate', self.prepared, 'd' * 64)

    def test_one_all_case_execution_closed_report_and_postrun_recheck(self):
        report = self.qualify(); self.assertEqual(report, self.verify())
        self.run.assert_called_once(); self.clean.assert_called_once()
        self.assertEqual(self.capture.call_count, 3)
        self.assertFalse(list(self.root.glob('zg-release-ha-*')))
        self.assertEqual(len(report['cases']), 14)
        self.assertFalse(report['releaseReady'])
        changed = deepcopy(report); changed['cases'][0]['observations'] += 1
        write_json(self.output / 'report.json', changed)
        with self.assertRaisesRegex(ValueError, 'summaries'): self.verify()

    def test_failed_command_retains_safe_evidence_and_original_failure_phase(self):
        self.command_failure = True
        with self.assertRaisesRegex(RuntimeError, 'scenario failed'): self.qualify()
        self.clean.assert_called_once()
        report = json.loads((self.output / 'report.json').read_text())
        self.assertEqual(report['failure'], {'phase': 'ha-cases', 'kind': 'RuntimeError'})
        self.assertEqual(report['status'], 'failed')
        self.assertEqual(set(report['evidence']), qualification.PUBLIC_FILES)
        with self.assertRaises(ValueError): self.verify()

    def test_cleanup_failure_and_postrun_identity_drift_cannot_pass(self):
        self.clean.side_effect = RuntimeError('cleanup uncertain')
        with self.assertRaisesRegex(RuntimeError, 'cleanup uncertain'): self.qualify()
        report = json.loads((self.output / 'report.json').read_text())
        self.assertEqual(report['failure']['phase'], 'cleanup')
        shutil.rmtree(self.output)
        self.clean.side_effect = self.cleanup
        self.capture.side_effect = [self.harness, {'changed': True}]
        with self.assertRaisesRegex(ValueError, 'inputs changed'): self.qualify()
        self.assertEqual(json.loads((self.output / 'report.json').read_text())['failure']['phase'], 'input-recheck')

    def test_report_and_retained_manifest_cannot_jointly_redefine_cases(self):
        self.qualify()
        changed = deepcopy(MANIFEST); changed[0]['configuration']['literal'] = 99
        write_json(self.output / 'manifest.json', changed)
        raw = json.loads((self.output / 'evidence/report.json').read_text()); raw['manifest'] = changed
        write_json(self.output / 'evidence/report.json', raw)
        report = json.loads((self.output / 'report.json').read_text())
        report['manifestSha256'] = digest(self.output / 'manifest.json')
        report['evidence'] = inventory(self.output, {'report.json'})
        write_json(self.output / 'report.json', report)
        with self.assertRaisesRegex(ValueError, 'mismatched'): self.verify()


if __name__ == '__main__': unittest.main()

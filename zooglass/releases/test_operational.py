"""Operational evidence boundaries without Java builds or running services."""
from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch, Mock

import operational
import operational_inputs
from compatibility_manifest import digest, write_json


class OperationalEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(operational, 'require_images'))

    def test_missing_images_fail_preflight_without_pull_or_container_creation(self):
        import subprocess
        images = {name: name + ':fixture@sha256:' + 'a' * 64 for name in ('postgres', 'jre', 'node', 'haproxy')}
        with patch.object(operational_inputs.subprocess, 'run') as run:
            operational_inputs.require_images({'images': images})
            self.assertEqual([call.args[0] for call in run.call_args_list],
                             [['docker', 'image', 'inspect', image] for image in images.values()])
            run.side_effect = subprocess.CalledProcessError(1, 'inspect')
            with self.assertRaisesRegex(ValueError, 'not prepared'):
                operational_inputs.require_images({'images': images})

    def test_failed_command_reaps_group_even_when_leader_has_exited(self):
        import subprocess
        process = Mock()
        process.__enter__ = Mock(return_value=process)
        process.__exit__ = Mock(return_value=False)
        process.pid = 123
        process.wait.side_effect = [1, 1, 1]
        process.poll.return_value = 1
        with tempfile.TemporaryDirectory() as temporary, patch.object(operational.subprocess, 'Popen', return_value=process), \
                patch.object(operational.os, 'killpg') as kill:
            with self.assertRaises(subprocess.CalledProcessError):
                operational.command(['fixture'], Path(temporary) / 'log', {}, 1)
        self.assertEqual(kill.call_args_list[0].args, (123, operational.signal.SIGTERM))
        self.assertEqual(kill.call_args_list[1].args, (123, operational.signal.SIGKILL))

    def test_prepared_executable_cannot_be_replaced_or_added_to(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            artifact = root / 'service.jar'; artifact.write_bytes(b'extracted bytes')
            bound = {'serviceSha256': digest(artifact)}
            write_json(root / 'manifest.json', {'format': 1, 'inputs': bound,
                                               'files': {'service.jar': digest(artifact)}})
            pin = digest(root / 'manifest.json')
            with patch.object(operational_inputs, 'candidate_identity', return_value=bound):
                self.assertEqual(operational_inputs.verify(root, pin, root), bound)
                (root / 'unexpected').write_text('extra')
                with self.assertRaisesRegex(ValueError, 'inventory'):
                    operational_inputs.verify(root, pin, root)
                (root / 'unexpected').unlink()
                artifact.write_bytes(b'changed')
                with self.assertRaisesRegex(ValueError, 'inventory'):
                    operational_inputs.verify(root, pin, root)
                with self.assertRaisesRegex(ValueError, 'retained pin'):
                    operational_inputs.verify(root, '0' * 64, root)

    def test_failed_check_records_failure_and_never_advances(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            bound = {'serviceSha256': 'a' * 64}
            with patch.object(operational, 'verify', return_value=bound), \
                    patch.object(operational, 'harness_identity', return_value={'haPreparation': {}}), \
                    patch.object(operational, 'command', side_effect=RuntimeError('check failed')) as run:
                with self.assertRaisesRegex(RuntimeError, 'check failed'):
                    operational.qualify(root / 'candidate', root / 'prepared', 'b' * 64, root / 'output')
            self.assertEqual(run.call_count, 1)
            report = json.loads((root / 'output/report.json').read_text())
            self.assertEqual(report['status'], 'failed')
            self.assertEqual(report['checks'], [])
            self.assertFalse(report['releaseReady'])

    def test_handover_requires_cleanup_and_matching_artifact(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            report = {'status': 'passed', 'identity': {'service': {'sha256': 'a' * 64}},
                      'results': [{'id': 2, 'status': 'passed', 'phase': 'complete', 'cleanup': 'failed'}]}
            write_json(root / 'report.json', report)
            with self.assertRaisesRegex(ValueError, 'cleanup'):
                operational.validate_handover(root, 'a' * 64, report['identity'])
            report['results'][0]['cleanup'] = 'verified-absent'
            write_json(root / 'report.json', report)
            with self.assertRaisesRegex(ValueError, 'cleanup'):
                operational.validate_handover(root, 'b' * 64, report['identity'])
            self.assertFalse((root / 'retained').exists())

    def handover(self, root):
        root.mkdir(parents=True, exist_ok=True)
        observations = [{'sequence': str(i), 'name': name, 'data': {}}
                        for i, name in enumerate(['receipt', 'takeover', 'receipt', 'snapshot'], 1)]
        (root / 'observations.jsonl').write_text(''.join(json.dumps(item) + '\n' for item in observations))
        (root / 'cleanup-verified.txt').write_text('Owned containers and network absent: abcdef012345\n')
        identity = {'service': {'sha256': 'a' * 64}}
        report = {'format': 1, 'purpose': 'bounded-real-fault-harness', 'qualification': False,
                  'status': 'passed', 'variation': 'normal', 'pauseMillis': 0, 'identity': identity,
                  'identityAfter': identity, 'identityFailure': None,
                  'results': [{'id': 2, 'name': 'orderly-handover', 'status': 'passed', 'phase': 'complete',
                               'cleanup': 'verified-absent', 'failures': [], 'durationMillis': 100,
                               'observations': 4, 'observationsSha256': digest(root / 'observations.jsonl'),
                               'observationsPath': 'case-02-orderly-handover/observations.jsonl'}]}
        write_json(root / 'report.json', report)
        return report, identity

    def test_handover_rejects_changed_identity_failures_counts_and_cleanup(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            original, identity = self.handover(root)
            operational.validate_handover(root, 'a' * 64, identity)
            for key, value in [('identityAfter', {}), ('identityFailure', {'message': 'failed'}),
                               ('qualification', True)]:
                changed = deepcopy(original); changed[key] = value
                write_json(root / 'report.json', changed)
                with self.subTest(field=key), self.assertRaises(ValueError):
                    operational.validate_handover(root, 'a' * 64, identity)
            for key, value in [('failures', [{'message': 'failed'}]), ('observations', 0),
                               ('observationsPath', '../wrong'), ('name', 'another-case')]:
                changed = deepcopy(original); changed['results'][0][key] = value
                write_json(root / 'report.json', changed)
                with self.subTest(field=key), self.assertRaises(ValueError):
                    operational.validate_handover(root, 'a' * 64, identity)
            write_json(root / 'report.json', original)
            (root / 'cleanup-verified.txt').write_text('cleanup attempted')
            with self.assertRaisesRegex(ValueError, 'cleanup marker'):
                operational.validate_handover(root, 'a' * 64, identity)

    def test_complete_report_requires_closed_inventory_and_valid_handover_semantics(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            handover, identity = self.handover(root / 'handover')
            (root / 'logs').mkdir()
            for name in operational.CHECKS: (root / 'logs' / (name + '.log')).write_text('passed')
            bound = {'serviceSha256': 'a' * 64}; harness = {'haPreparation': identity}
            report = {'format': 1, 'scope': operational.SCOPE, 'status': 'passed', 'releaseReady': False,
                      'pending': operational.PENDING, 'checks': [{'name': name, 'status': 'passed'} for name in operational.CHECKS],
                      'inputs': bound, 'preparedManifestSha256': 'b' * 64, 'harness': harness,
                      'evidence': operational.inventory(root)}
            with patch.object(operational, 'verify', return_value=bound), patch.object(operational, 'harness_identity', return_value=harness):
                write_json(root / 'report.json', report)
                operational.verify_report(root, digest(root / 'report.json'), root, root, 'b' * 64)
                handover['identityAfter'] = {}
                write_json(root / 'handover/report.json', handover)
                report['evidence'] = operational.inventory(root, {'report.json'})
                write_json(root / 'report.json', report)
                with self.assertRaisesRegex(ValueError, 'handover'):
                    operational.verify_report(root, digest(root / 'report.json'), root, root, 'b' * 64)
                (root / 'unexpected-secret.txt').write_text('must not be retained')
                report['evidence'] = operational.inventory(root, {'report.json'})
                write_json(root / 'report.json', report)
                with self.assertRaisesRegex(ValueError, 'Incomplete'):
                    operational.verify_report(root, digest(root / 'report.json'), root, root, 'b' * 64)

    def test_failed_handover_retains_only_available_allowlisted_diagnostics(self):
        import subprocess
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            def run(arguments, log, env, timeout):
                log.write_text('fixture command')
                if '--case' not in arguments:
                    return
                source = Path(arguments[arguments.index('--output') + 1])
                self.assertEqual(root.resolve(), source.parent.parent)
                fixture = source / 'case-02-orderly-handover/fixture'
                fixture.mkdir(parents=True)
                write_json(source / 'report.json', {'status': 'failed', 'reason': 'setup failure'})
                (fixture.parent / 'observations.jsonl').write_text('')
                (fixture / 'private-key.pem').write_text('SECRET')
                raise subprocess.CalledProcessError(1, arguments)
            with patch.object(operational, 'verify', return_value={'serviceSha256': 'a' * 64}), \
                    patch.object(operational, 'harness_identity', return_value={'haPreparation': {}}), \
                    patch.object(operational, 'command', side_effect=run):
                with self.assertRaises(subprocess.CalledProcessError):
                    operational.qualify(root / 'candidate', root / 'prepared', 'b' * 64, root / 'output')
            output = root / 'output'
            report = json.loads((output / 'report.json').read_text())
            self.assertEqual('failed', report['status'])
            self.assertEqual(operational.CHECKS[:2], [item['name'] for item in report['checks']])
            self.assertEqual('failed', json.loads((output / 'handover/report.json').read_text())['status'])
            self.assertEqual({'report.json', 'observations.jsonl'}, {p.name for p in (output / 'handover').iterdir()})
            self.assertFalse(any('SECRET' in p.read_text() for p in output.rglob('*') if p.is_file()))

    def test_handover_diagnostics_do_not_follow_symlinks(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary); source = root / 'source'; source.mkdir()
            secret = root / 'private-key'; secret.write_text('SECRET')
            (source / 'report.json').symlink_to(secret)
            with self.assertRaisesRegex(ValueError, 'Unsafe'):
                operational.retain_handover(source, root / 'retained')
            self.assertFalse((root / 'retained').exists())

    def test_failure_messages_do_not_embed_exception_secrets(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            with patch.object(operational, 'verify', return_value={'serviceSha256': 'a' * 64}), \
                    patch.object(operational, 'harness_identity', return_value={'haPreparation': {}}), \
                    patch.object(operational, 'command', side_effect=RuntimeError('SECRET')):
                with self.assertRaises(RuntimeError):
                    operational.qualify(root / 'candidate', root / 'prepared', 'b' * 64, root / 'output')
            self.assertNotIn('SECRET', (root / 'output/report.json').read_text())

    def test_report_rejects_missing_checks_and_altered_evidence(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            valid = {'format': 1, 'scope': operational.SCOPE, 'status': 'passed',
                     'releaseReady': False, 'pending': operational.PENDING,
                     'checks': [{'name': name, 'status': 'passed'} for name in operational.CHECKS],
                     'inputs': {}, 'preparedManifestSha256': 'a' * 64, 'harness': {}, 'evidence': {}}
            with patch.object(operational, 'verify', return_value={}), \
                    patch.object(operational, 'harness_identity', return_value={'haPreparation': {}}):
                for key, changed in (('checks', valid['checks'][:-1]), ('releaseReady', True),
                                     ('pending', []), ('evidence', {'missing.log': 'c' * 64}), ('evidence', {})):
                    report = deepcopy(valid); report[key] = changed
                    write_json(root / 'report.json', report)
                    with self.assertRaisesRegex(ValueError, 'Incomplete'):
                        operational.verify_report(root, digest(root / 'report.json'), root, root, 'a' * 64)


if __name__ == '__main__':
    unittest.main()

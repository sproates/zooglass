"""Exercise the real on-disk journal with a simulated registry and signed inputs."""
from hashlib import sha256
import json
import os
import subprocess
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import npm_publication as npm
from test_npm_registry import archive


class PublicationTests(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.journal = Path(root.name) / 'release'
        directory = Path(root.name) / 'transfer'
        (directory / 'downloads').mkdir(parents=True)
        self.raw = archive()
        self.file = directory / 'downloads' / 'zooglass-browser-0.1.5.tgz'
        self.file.write_bytes(self.raw)
        self.inputs = dict(directory=directory, browser_pin='b'*64, package_pin='a'*64,
                           assets_pin='c'*64, account='alice', previous_tags={'latest': '0.1.4'})
        manifest = {'version': '0.1.5', 'signedPackageSha256': 'a'*64,
                    'files': {self.file.name: {'bytes': len(self.raw), 'sha256': sha256(self.raw).hexdigest()}}}
        self.enterContext(patch.object(npm.browser_candidate, 'verify', return_value=manifest))
        self.owner = self.enterContext(patch.object(npm, 'check_owner'))
        self.observed = ({'latest': '0.1.4'}, False)
        self.published = ({'latest': '0.1.4', 'candidate': '0.1.5'}, True)
        self.promoted = ({'latest': '0.1.5', 'candidate': '0.1.5'}, True)
        self.enterContext(patch.object(npm.registry, 'observe', side_effect=lambda v, raw: self.observed))
        self.publish = self.enterContext(patch.object(npm.registry, 'publish'))
        self.promote = self.enterContext(patch.object(npm.registry, 'promote'))
        self.identity, _ = npm.plan(**self.inputs)

    def advance(self, operation='npm-publish', evidence='e'*64, **options):
        def verify(stage):
            self.assertEqual(stage, operation)
            self.assertTrue((self.journal.parent / '.latest-promotion.lock').exists())
            return evidence
        return npm.advance(self.journal, **self.inputs, operation=operation, verify_prerequisites=verify,
                           approval_pin=npm.approval_digest(operation, self.identity, 'e'*64), **options)

    def test_acknowledged_publish_waits_only_for_the_unchanged_predecessor(self):
        with patch.object(npm.registry, 'observe', side_effect=[
                self.observed, self.observed, self.observed, self.published]), patch('time.sleep') as sleep:
            self.assertEqual(self.advance()['tags'], self.published[0])
            self.assertEqual(sleep.call_count, 2)
        self.publish.assert_called_once()

    def test_unexpected_latest_stops_without_waiting(self):
        with patch.object(npm.registry, 'observe', side_effect=[self.observed, self.promoted]), \
                patch('time.sleep') as sleep, self.assertRaisesRegex(ValueError, 'Unconfirmed'):
            self.advance()
        sleep.assert_not_called()
        self.publish.assert_called_once()

    def test_observe_only_never_starts_an_operation(self):
        with self.assertRaisesRegex(ValueError, 'intent'):
            self.advance(observe_only=True)
        self.publish.assert_not_called()
        self.publish.side_effect = TimeoutError()
        with self.assertRaises(TimeoutError):
            self.advance()
        self.observed = self.published
        self.advance(observe_only=True)
        self.publish.assert_called_once()

    def decision(self, operation='npm-publish', **changes):
        marker = self.journal / f'{operation}.intent.json'
        failure = self.journal / f'{operation}.unconfirmed.json'
        evidence = self.journal / f'{operation}.auth-evidence.txt'
        evidence.write_text('CLI stopped. Operator confirmed the challenge expired without approval.')
        decision = dict(operation=operation, intentSha256=sha256(marker.read_bytes()).hexdigest(),
                        failureSha256=sha256(failure.read_bytes()).hexdigest() if failure.exists() else '0'*64,
                        processEnded=True, authentication='expired-without-approval',
                        decision='authorise-one-new-challenge', evidenceSha256=sha256(evidence.read_bytes()).hexdigest())
        path = self.journal / f'{operation}.auth-recovery.json'
        path.write_text(json.dumps({**decision, **changes}))
        return sha256(path.read_bytes()).hexdigest()

    def test_recovery_reads_override_a_conflicting_home_registry(self):
        home = self.journal.parent
        (home / '.npmrc').write_text('@zooglass:registry=https://example.invalid/\n')
        run = subprocess.run
        checked = []

        def inspect(command, *, cwd, env, **kwargs):
            if command[1] == 'profile':
                output = '{"tfa":{"mode":"auth-and-writes"}}'
            else:
                self.assertEqual(command[1:3], ['view', '@zooglass/browser'])
                # Ask the installed CLI to resolve configuration without sending a request.
                scope = run(['npm', 'config', 'get', '@zooglass:registry', '--offline',
                             '--registry=https://registry.npmjs.org/'], cwd=cwd, env=env,
                            capture_output=True, text=True, check=True)
                self.assertEqual(scope.stdout.strip(), 'https://registry.npmjs.org/')
                checked.append(command[3])
                output = '["0.1.4"]' if command[3] == 'versions' else '{"latest":"0.1.4"}'
            return subprocess.CompletedProcess(command, 0, output)

        with patch.dict(os.environ, HOME=str(home)), patch.object(subprocess, 'run', side_effect=inspect):
            npm.npm_recovery.check_account({'operation': 'npm-publish', 'plan': self.identity})
        self.assertEqual(checked, ['versions', 'dist-tags'])

    def test_failed_auth_needs_a_reviewed_decision_and_cannot_repeat(self):
        self.publish.side_effect = npm.registry.UnconfirmedWrite()
        with self.assertRaises(npm.registry.UnconfirmedWrite):
            self.advance()
        marker = self.journal / 'npm-publish.intent.json'
        original = marker.read_bytes()
        with self.assertRaisesRegex(ValueError, 'Unresolved'):
            self.advance()
        for change in (dict(intentSha256='a'*64), dict(processEnded=1), dict(authentication='unknown')):
            with self.assertRaises(ValueError):
                self.advance(recovery_pin=self.decision(**change))
        decision = self.decision()
        with self.assertRaises(ValueError):
            self.advance(recovery_pin='0'*64)
        evidence = self.journal / 'npm-publish.auth-evidence.txt'
        evidence.write_text('changed')
        with self.assertRaises(ValueError):
            self.advance(recovery_pin=decision)
        decision = self.decision()
        owner = ['{"tfa":{"mode":"auth-and-writes"}}', '["0.1.4"]', '{"latest":"0.1.4"}']
        with patch('npm_recovery.query', side_effect=owner[:-1] + ['{}']), self.assertRaises(ValueError):
            self.advance(recovery_pin=decision)
        self.publish.assert_called_once()
        with patch('npm_recovery.query', side_effect=owner), self.assertRaises(npm.registry.UnconfirmedWrite):
            self.advance(recovery_pin=decision)
        with self.assertRaisesRegex(ValueError, 'already used'):
            self.advance(recovery_pin=decision)
        self.assertEqual(marker.read_bytes(), original)
        self.assertEqual(self.publish.call_count, 2)
        self.observed = self.published
        self.advance(observe_only=True)
        self.assertEqual(self.publish.call_count, 2)

    def test_acknowledgement_or_interruption_cannot_be_reclassified_as_auth_failure(self):
        with patch('time.sleep'), self.assertRaisesRegex(ValueError, 'Unconfirmed'):
            self.advance()
        with self.assertRaises(FileNotFoundError):
            self.advance(recovery_pin=self.decision())
        self.publish.assert_called_once()

    def test_first_publish_processing_blocks_auth_recovery(self):
        self.inputs['previous_tags'] = {}
        self.identity, _ = npm.plan(**self.inputs)
        self.observed = ({}, False)
        self.publish.side_effect = npm.registry.UnconfirmedWrite()
        with self.assertRaises(npm.registry.UnconfirmedWrite):
            self.advance()
        with patch('npm_recovery.query', side_effect=['{"tfa":{"mode":"auth-and-writes"}}',
                                                     '{"@zooglass/browser":"read-write"}']):
            with self.assertRaisesRegex(ValueError, 'processing'):
                self.advance(recovery_pin=self.decision())
        self.publish.assert_called_once()

    def test_latest_auth_recovery_preserves_candidate(self):
        self.publish.side_effect = lambda *_: setattr(self, 'observed', self.published)
        self.advance()
        self.promote.side_effect = npm.registry.UnconfirmedWrite()
        with self.assertRaises(npm.registry.UnconfirmedWrite):
            self.advance('npm-latest')
        self.promote.side_effect = lambda *_: setattr(self, 'observed', self.promoted)
        owner = ['{"tfa":{"mode":"auth-and-writes"}}', '["0.1.4","0.1.5"]', json.dumps(self.published[0])]
        with patch('npm_recovery.query', side_effect=owner):
            self.advance('npm-latest', recovery_pin=self.decision('npm-latest'))
        self.assertEqual(self.promote.call_count, 2)
        self.publish.assert_called_once()

    def test_lost_responses_resume_without_duplicate_writes(self):
        for operation, write, after in [('npm-publish', self.publish, self.published),
                                        ('npm-latest', self.promote, self.promoted)]:
            def lose_response(*args):
                self.assertTrue((self.journal / (operation + '.intent.json')).exists())
                raise TimeoutError()
            write.side_effect = lose_response
            with self.assertRaises(TimeoutError):
                self.advance(operation)
            with self.assertRaisesRegex(ValueError, 'Unresolved'):
                self.advance(operation)
            self.observed = after
            self.assertEqual(self.advance(operation)['tags'], after[0])
            self.advance(operation)
            self.assertEqual(write.call_count, 1)
        self.publish.assert_called_once_with('0.1.5', self.raw)
        self.promote.assert_called_once_with('0.1.5')
        self.observed = self.published
        with self.assertRaisesRegex(ValueError, 'Unresolved'):
            self.advance('npm-latest')

    def test_first_publish_and_tag_readback(self):
        self.inputs['previous_tags'] = {}
        self.identity, _ = npm.plan(**self.inputs)
        self.observed = ({}, False)
        self.publish.side_effect = lambda *_: setattr(self, 'observed', ({'candidate': '0.1.5'}, True))
        self.promote.side_effect = lambda *_: setattr(self, 'observed', self.promoted)
        self.assertEqual(self.advance()['tags'], {'candidate': '0.1.5'})
        self.assertEqual(self.advance('npm-latest')['tags'], self.promoted[0])
        self.owner.assert_called_with('alice')

    def test_changed_prerequisites_and_ownership(self):
        with self.assertRaisesRegex(ValueError, 'approval'):
            self.advance(evidence='d'*64)
        self.owner.side_effect = ValueError('changed owner')
        with self.assertRaisesRegex(ValueError, 'changed owner'):
            self.advance()
        self.file.write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError, 'Changed npm transfer'):
            self.advance()
        self.publish.assert_not_called()

    def test_unexpected_state_and_missing_evidence(self):
        for self.observed in (self.published, self.promoted, ({}, False)):
            with self.assertRaisesRegex(ValueError, 'prior'):
                self.advance()
        with self.assertRaises(FileNotFoundError):
            self.advance('npm-latest')
        self.publish.assert_not_called()
        self.promote.assert_not_called()

    def test_unconfirmed_result_and_tampered_intent(self):
        with patch('time.sleep') as sleep, self.assertRaisesRegex(ValueError, 'Unconfirmed'):
            self.advance()
        self.assertEqual(sleep.call_count, 7)
        self.observed = self.published
        (self.journal / 'npm-publish.intent.json').write_text('{}')
        with self.assertRaisesRegex(ValueError, 'Conflicting'):
            self.advance()
        self.assertEqual(self.publish.call_count, 1)


if __name__ == '__main__':
    unittest.main()

"""Coordinator unit fixtures only: no signing, transport or release qualification claim."""
import copy
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import coordination

from coordination import PURPOSE, STAGES, RehearsalCoordinator

PIN = 'a' * 64
SOURCE = 'b' * 40


def interrupt(*args):
    raise TimeoutError('fixture interruption')


class FixtureBackend:
    purpose = PURPOSE

    def __init__(self):
        self.observations = {}
        self.calls = []
        self.latest = {'website': None, 'github': None}
        self.before = lambda stage, identity: None
        self.after = lambda stage, identity: None

    def inspect(self, stage, identity):
        return copy.deepcopy(self.observations.get((identity['packageSha256'], stage), {'state': 'absent'}))

    def pointers(self):
        return copy.deepcopy(self.latest)

    def complete(self, stage, identity):
        self.observations[(identity['packageSha256'], stage)] = {
            'state': 'matching', 'purpose': PURPOSE, 'stage': stage,
            'identity': copy.deepcopy(identity), 'operationId': 'fixture-' + stage,
            'evidenceSha256': 'c' * 64,
        }
        if stage in {'website-latest', 'github-latest'}:
            self.latest[stage.split('-')[0]] = {
                'version': identity['version'], 'packageSha256': identity['packageSha256']}

    def execute(self, stage, identity, intent):
        if stage in {'github-draft', 'github-publish', 'github-latest'}:
            if intent['makeLatest'] != (stage == 'github-latest'):
                raise AssertionError('GitHub latest policy mismatch')
        self.before(stage, identity)
        self.calls.append(stage)
        self.complete(stage, identity)
        self.after(stage, identity)


class CoordinationTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.manifest = {'version': '0.1.4', 'tag': 'v0.1.4', 'sourceCommit': SOURCE,
                         'status': 'signed-local-qualified', 'releaseReady': False,
                         'pending': ['protected-deployment', 'versioned-documentation']}
        self.backend = FixtureBackend()
        self.verifications = []
        self.coordinator = self.make()

    def make(self, pin=PIN, manifest=None):
        def verify(requested_pin):
            self.assertEqual(pin, requested_pin)
            self.verifications.append(requested_pin)
            return copy.deepcopy(manifest or self.manifest)
        return RehearsalCoordinator(self.root, pin, verify, self.backend, purpose=PURPOSE)

    def through(self, last, coordinator=None):
        owner = coordinator or self.coordinator
        for stage in STAGES[:STAGES.index(last) + 1]:
            owner.advance(stage)

    def test_order_and_durable_intent_before_every_external_action(self):
        def check(stage, identity):
            intent = json.loads((self.coordinator.journal / (stage + '.intent.json')).read_text())
            self.assertEqual(identity['packageSha256'], intent['packageSha256'])
            self.assertEqual(stage, intent['stage'])
            self.assertFalse((self.coordinator.journal / (stage + '.result.json')).exists())
        self.backend.before = check
        self.through('closeout')
        self.assertEqual(list(STAGES), self.backend.calls)
        self.assertEqual({'website': self.coordinator.target, 'github': self.coordinator.target}, self.backend.latest)
        self.assertGreaterEqual(len(self.verifications), len(STAGES) + 1)
        self.assertFalse(self.manifest['releaseReady'])
        self.assertEqual(PURPOSE, json.loads((self.coordinator.journal / 'release.json').read_text())['purpose'])

    def test_out_of_order_and_conflicting_artifacts_never_mutate(self):
        with self.assertRaises(ValueError):
            self.coordinator.advance('central-publish')
        self.backend.observations[(PIN, 'central-stage')] = {'state': 'conflict'}
        with self.assertRaisesRegex(ValueError, 'Conflicting'):
            self.coordinator.advance('central-stage')
        self.assertEqual([], self.backend.calls)

    def test_lost_response_reconciles_inspection_without_uploading_again(self):
        def interrupt(stage, identity):
            raise TimeoutError('lost response')
        self.backend.after = interrupt
        with self.assertRaises(TimeoutError):
            self.coordinator.advance('central-stage')
        self.assertFalse((self.coordinator.journal / 'central-stage.result.json').exists())
        self.backend.after = lambda stage, identity: None
        self.make().advance('central-stage')
        self.assertEqual(['central-stage'], self.backend.calls)

    def test_absent_after_ambiguous_attempt_never_retries(self):
        self.backend.before = interrupt
        with self.assertRaises(TimeoutError):
            self.coordinator.advance('central-stage')
        self.backend.before = lambda stage, identity: None
        with self.assertRaisesRegex(ValueError, 'Ambiguous'):
            self.make().advance('central-stage')
        self.assertEqual([], self.backend.calls)

    def test_existing_matching_external_state_is_adopted_without_mutation(self):
        self.backend.complete('central-stage', self.coordinator.identity)
        self.coordinator.advance('central-stage')
        self.assertEqual([], self.backend.calls)

    def test_central_published_service_or_docs_failure_keeps_latest_unchanged(self):
        for stop in ['github-publish', 'docs-deploy']:
            with self.subTest(stage=stop), tempfile.TemporaryDirectory() as directory:
                owner = RehearsalCoordinator(directory, PIN, lambda pin: self.manifest, self.backend, purpose=PURPOSE)
                self.through(STAGES[STAGES.index(stop) - 1], owner)
                self.backend.before = interrupt
                with self.assertRaises(TimeoutError):
                    owner.advance(stop)
                self.assertEqual({'website': None, 'github': None}, self.backend.latest)
                self.backend.before = lambda stage, identity: None

    def test_resume_between_latest_updates_and_refuse_newer_release(self):
        self.through('website-latest')
        self.assertIsNone(self.backend.latest['github'])
        self.make().advance('github-latest')
        self.assertEqual(self.coordinator.target, self.backend.latest['github'])
        newer = {**self.manifest, 'version': '0.1.5', 'tag': 'v0.1.5'}
        self.through('closeout', self.make('d' * 64, newer))
        calls = list(self.backend.calls)
        with self.assertRaisesRegex(ValueError, 'Latest pointers changed'):
            self.make().advance('github-latest')
        self.assertEqual(calls, self.backend.calls)

    def test_lost_latest_response_is_reconciled_without_repeating_update(self):
        self.through('docs-verify')
        self.backend.after = interrupt
        with self.assertRaises(TimeoutError):
            self.coordinator.advance('website-latest')
        self.assertEqual(self.coordinator.target, self.backend.latest['website'])
        self.backend.after = lambda stage, identity: None
        self.make().advance('website-latest')
        self.assertEqual(1, self.backend.calls.count('website-latest'))
        self.make().advance('github-latest')

    def test_reported_promotion_without_pointer_change_cannot_complete(self):
        self.through('docs-verify')
        self.backend.after = lambda stage, identity: self.backend.latest.update(website=None)
        with self.assertRaisesRegex(ValueError, 'actual latest pointers'):
            self.coordinator.advance('website-latest')
        self.assertFalse((self.coordinator.journal / 'website-latest.result.json').exists())

    def test_failed_result_write_keeps_intent_and_reconciles_without_reexecution(self):
        real_write = coordination._write
        def fail_result(path, value):
            if path.name == 'central-stage.result.json':
                raise OSError('fixture disk failure')
            real_write(path, value)
        with patch('coordination._write', side_effect=fail_result), self.assertRaises(OSError):
            self.coordinator.advance('central-stage')
        self.make().advance('central-stage')
        self.assertEqual(['central-stage'], self.backend.calls)

    def test_package_content_verifier_failure_blocks_next_action(self):
        self.coordinator.advance('central-stage')
        self.coordinator.verify_package = lambda pin: (_ for _ in ()).throw(ValueError('modified package bytes'))
        with self.assertRaisesRegex(ValueError, 'modified package bytes'):
            self.coordinator.advance('staged-consumer')
        self.assertEqual(['central-stage'], self.backend.calls)

    def test_completed_pointer_rollback_is_not_reported_as_success(self):
        self.through('website-latest')
        self.backend.latest['website'] = None
        with self.assertRaisesRegex(ValueError, 'actual latest pointers'):
            self.coordinator.advance('website-latest')

    def test_stale_first_promotion_refused(self):
        self.through('docs-verify')
        self.backend.latest['website'] = {'version': '0.1.5', 'packageSha256': 'd' * 64}
        with self.assertRaisesRegex(ValueError, 'stale'):
            self.coordinator.advance('website-latest')
        self.assertNotIn('website-latest', self.backend.calls)

    def test_shared_promotion_lock_blocks_another_release(self):
        self.through('docs-verify')
        lock = self.root / '.promotion.lock'
        lock.write_text('another release owns promotion')
        with self.assertRaisesRegex(ValueError, 'locked'):
            self.coordinator.advance('website-latest')
        self.assertTrue(lock.exists())
        self.assertNotIn('website-latest', self.backend.calls)

    def test_wrong_evidence_and_tampered_result_refused(self):
        for field, value in [('purpose', 'live'), ('stage', 'docs-deploy'),
                             ('identity', {}), ('evidenceSha256', 'no'), ('operationId', '')]:
            with self.subTest(field=field):
                self.backend.complete('central-stage', self.coordinator.identity)
                self.backend.observations[(PIN, 'central-stage')][field] = value
                with self.assertRaises(ValueError):
                    self.coordinator.advance('central-stage')
        self.backend.complete('central-stage', self.coordinator.identity)
        self.coordinator.advance('central-stage')
        path = self.coordinator.journal / 'central-stage.result.json'
        value = json.loads(path.read_text())
        value['operationId'] = 'different'
        path.write_text(json.dumps(value))
        with self.assertRaisesRegex(ValueError, 'Recorded result'):
            self.coordinator.advance('central-stage')

    def test_package_reverification_and_other_package_refused(self):
        self.coordinator.advance('central-stage')
        with self.assertRaisesRegex(ValueError, 'different package'):
            self.make('d' * 64).advance('central-stage')
        self.manifest['sourceCommit'] = 'e' * 40
        with self.assertRaisesRegex(ValueError, 'identity changed'):
            self.coordinator.advance('staged-consumer')

    def test_changed_prerequisite_observation_result_or_intent_blocks_promotion(self):
        for corruption in ['external-conflict', 'recorded-operation', 'missing-intent', 'changed-intent']:
            with self.subTest(corruption=corruption), tempfile.TemporaryDirectory() as directory:
                backend = FixtureBackend()
                owner = RehearsalCoordinator(directory, PIN, lambda pin: self.manifest,
                                             backend, purpose=PURPOSE)
                self.through('docs-verify', owner)
                if corruption == 'external-conflict':
                    backend.observations[(PIN, 'docs-verify')] = {'state': 'conflict'}
                elif corruption == 'recorded-operation':
                    path = owner.journal / 'docs-verify.result.json'
                    value = json.loads(path.read_text())
                    value['operationId'] = 'unrelated-operation'
                    path.write_text(json.dumps(value))
                elif corruption == 'missing-intent':
                    (owner.journal / 'docs-verify.intent.json').unlink()
                else:
                    path = owner.journal / 'github-publish.intent.json'
                    value = json.loads(path.read_text())
                    value['makeLatest'] = True
                    path.write_text(json.dumps(value))
                with self.assertRaises(ValueError):
                    owner.advance('website-latest')
                self.assertNotIn('website-latest', backend.calls)
                self.assertEqual({'website': None, 'github': None}, backend.latest)

    def test_directory_ancestry_is_synced_before_external_action(self):
        owner = RehearsalCoordinator(self.root / 'new' / 'journals', PIN,
                                     lambda pin: self.manifest, self.backend, purpose=PURPOSE)
        opened = []
        real_open = os.open
        def record_open(path, flags, *args, **kwargs):
            opened.append(Path(path))
            return real_open(path, flags, *args, **kwargs)
        def before(stage, identity):
            ancestors = [owner.root.parent.parent, owner.root.parent, owner.root, owner.journal]
            for directory in ancestors:
                self.assertIn(directory, opened)
            self.assertEqual(sorted(opened.index(path) for path in ancestors),
                             [opened.index(path) for path in ancestors])
        self.backend.before = before
        with patch('coordination.os.open', side_effect=record_open):
            owner.advance('central-stage')

    def test_directory_sync_failure_blocks_mutation_and_retry_resyncs(self):
        owner = RehearsalCoordinator(self.root / 'new' / 'journals', PIN,
                                     lambda pin: self.manifest, self.backend, purpose=PURPOSE)
        descriptors = {}
        real_open, real_fsync = os.open, os.fsync
        def record_open(path, flags, *args, **kwargs):
            descriptor = real_open(path, flags, *args, **kwargs)
            descriptors[descriptor] = Path(path)
            return descriptor
        def fail_parent(descriptor):
            if descriptors.get(descriptor) == owner.root.parent:
                raise OSError('fixture directory sync failure')
            real_fsync(descriptor)
        for attempt in range(2):
            with self.subTest(attempt=attempt), patch('coordination.os.open', side_effect=record_open), \
                    patch('coordination.os.fsync', side_effect=fail_parent):
                with self.assertRaisesRegex(OSError, 'directory sync failure'):
                    owner.advance('central-stage')
                self.assertEqual([], self.backend.calls)
                self.assertFalse((owner.journal / 'central-stage.intent.json').exists())
        owner.advance('central-stage')
        self.assertEqual(['central-stage'], self.backend.calls)

    def test_live_ready_or_unqualified_packages_cannot_enter_rehearsal(self):
        for key, value in [('releaseReady', True), ('pending', []), ('status', 'passed'),
                           ('tag', 'embedded-v0.1.4'), ('version', '0.1.4-rc1')]:
            with self.subTest(field=key), self.assertRaises(ValueError):
                self.make(manifest={**self.manifest, key: value})
        with self.assertRaisesRegex(ValueError, 'Only offline'):
            RehearsalCoordinator(self.root, PIN, lambda pin: self.manifest, self.backend, purpose='live')


@unittest.skipUnless(os.environ.get('ZOOGLASS_PACKAGE_REHEARSAL'),
                     'Requires an explicitly prepared signed package; tests never prepare it')
class PreparedCoordinationTest(unittest.TestCase):
    def test_genuine_package_verification_with_synthetic_external_recovery(self):
        from signed_package import verify_package

        root = Path(os.environ['ZOOGLASS_PACKAGE_REHEARSAL'])
        reference = json.loads((root / 'reference.json').read_text())
        self.assertEqual('local-rehearsal-only', reference['purpose'])
        package = root / 'package'
        keyring = package / 'embedded/evidence/public-key.asc'
        pin = reference['packageManifestSha256']
        def verify(requested_pin):
            return verify_package(package, requested_pin, keyring, reference['primaryFingerprint'])
        backend = FixtureBackend()
        with tempfile.TemporaryDirectory() as directory:
            owner = RehearsalCoordinator(directory, pin, verify, backend, purpose=PURPOSE)
            backend.after = interrupt
            with self.assertRaises(TimeoutError):
                owner.advance('central-stage')
            backend.after = lambda stage, identity: None
            resumed = RehearsalCoordinator(directory, pin, verify, backend, purpose=PURPOSE)
            for stage in STAGES:
                resumed.advance(stage)
            self.assertEqual(list(STAGES), backend.calls)
            self.assertEqual(PURPOSE, resumed.identity['purpose'])
            self.assertFalse(verify(pin)['releaseReady'])


if __name__ == '__main__':
    unittest.main(verbosity=2)

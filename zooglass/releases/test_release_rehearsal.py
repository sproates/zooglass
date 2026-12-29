"""No registry, workflow, signing, or build access is needed."""
from dataclasses import replace
from pathlib import Path
import tempfile
import unittest

from approval_rehearsal import (Authority, Decision, Execution, Observation, OPERATIONS,
                                Protection, Rejected, Review, simulate)
from replay_release import RECORDS, inventory, verify_file, verify_npm


class ReviewTests(unittest.TestCase):
    def setUp(self):
        self.review = Review('run', 'nonce', 'candidate', 'owner', 'approved-workflow')
        self.request = Execution('candidate', 'approved-workflow', 'stage', 1)
        self.authority = Authority(self.review)
        self.authority.decide(self.review, Decision.APPROVE)

    def test_missing_or_denied_review(self):
        state = Authority(self.review)
        with self.assertRaises(Rejected):
            state.reserve(self.request)
        state.decide(self.review, Decision.DENY)
        state.replace_worker()
        with self.assertRaises(Rejected):
            state.reserve(replace(self.request, generation=2))
        for decided in (state, self.authority):
            with self.assertRaises(Rejected):
                decided.decide(self.review, Decision.APPROVE)
        self.assertEqual(simulate('candidate', {}, Decision.DENY), ['deny', 'blocked before reservation'])

    def test_expiry_survives_worker_replacement(self):
        self.authority.now = self.authority.expires
        self.authority.replace_worker()
        with self.assertRaises(Rejected):
            self.authority.reserve(replace(self.request, generation=2))
        with self.assertRaises(Rejected):
            Authority(self.review, expires=0).decide(self.review, Decision.APPROVE)

    def test_review_binds_original_candidate_and_attempt(self):
        for key, value in dict(run='new', nonce='other', candidate='changed', attempt=2,
                               reviewer='other', workflow='other', environment='writer').items():
            with self.subTest(key), self.assertRaises(Rejected):
                Authority(self.review).decide(replace(self.review, **{key: value}), Decision.APPROVE)

    def test_worker_skipping_its_own_checks_still_faces_independent_gate(self):
        for key, value in dict(workflow='changed', candidate='changed', operation='npm-latest',
                               dependencies='changed', environment='test', ref='refs/heads/fork',
                               repository='fork', event='pull_request', issuer='untrusted').items():
            with self.subTest(key), self.assertRaises(Rejected):
                self.authority.reserve(replace(self.request, **{key: value}))

    def test_protection_must_be_available_and_enforced(self):
        for protection in (Protection(online=False), Protection(bypass=True), Protection(enabled=False)):
            state = Authority(self.review, protection=protection)
            state.decide(self.review, Decision.APPROVE)
            with self.subTest(protection), self.assertRaises(Rejected):
                state.reserve(self.request)

    def test_observation_belongs_to_one_intent(self):
        intent = self.authority.reserve(self.request)
        for key, value in dict(candidate='other', operation='other', identity=('other', 'nonce', 0, 1)).items():
            wrong = replace(intent, **{key: value})
            with self.subTest(key), self.assertRaises(Rejected):
                self.authority.observe(self.request, Observation(wrong, 'verified'))
        self.assertEqual(self.authority.pending, intent)

    def test_replacement_observes_only_and_fences_old_worker(self):
        state = self.authority
        observation = Observation(state.reserve(self.request), 'verified')
        state.replace_worker()
        fresh = replace(self.request, generation=2)
        with self.assertRaises(Rejected):
            state.reserve(fresh)
        with self.assertRaises(Rejected):
            state.observe(self.request, observation)
        with self.assertRaises(Rejected):
            state.observe(fresh, replace(observation, evidence='pending'))
        state.observe(fresh, observation)
        self.assertEqual(state.completed, ['stage'])
        with self.assertRaises(Rejected):
            state.reserve(fresh)

    def test_full_sequence_and_missing_observations(self):
        evidence = dict.fromkeys(OPERATIONS, 'verified')
        trace = simulate('candidate', evidence, Decision.APPROVE)
        self.assertEqual(trace.count('approve'), 1)
        self.assertEqual([s for s in trace if s.startswith('reserve ')], ['reserve ' + op for op in OPERATIONS])
        self.assertIn('worker 2 observed npm-candidate', trace)
        self.assertEqual(trace[-1], 'worker 2 observed closeout')
        for step in OPERATIONS:
            with self.subTest(step), self.assertRaises(Rejected):
                simulate('candidate', dict(evidence, **{step: 'unknown'}), Decision.APPROVE)


class EvidenceTests(unittest.TestCase):
    def test_changed_inventory_stops_before_decoding(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            for record in RECORDS:
                path = root / (record + '.json')
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(b'invalid')
            with self.assertRaisesRegex(ValueError, 'record inventory'):
                inventory(root)
            with self.assertRaisesRegex(ValueError, 'Evidence mismatch'):
                verify_file(path, '0' * 64)

    def test_premature_latest_rejected(self):
        key = 'publication-journal/npm-publish'
        plan = {'integrity': 'expected'}
        result = {'tags': {'candidate': '0.1.6', 'latest': '0.1.5'}, 'intentSha256': 'pin', **plan}
        records = {key + '.intent': {'operation': 'npm-publish', 'plan': plan},
                   key + '.result': result, 'publication-journal/npm-plan': plan}
        hashes = {key + '.intent': 'pin'}
        verify_npm(records, hashes, 'npm-publish', '0.1.5')
        result['tags']['latest'] = '0.1.6'
        with self.assertRaises(ValueError):
            verify_npm(records, hashes, 'npm-publish', '0.1.5')


if __name__ == '__main__':
    unittest.main()

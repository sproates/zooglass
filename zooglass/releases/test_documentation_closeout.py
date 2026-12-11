"""Latest gates, mutation ambiguity and stale-state refusal with controlled clients."""
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import documentation_closeout as closeout
from release_assets import encoded
import test_site_evidence as fixtures


class CloseoutTests(unittest.TestCase):
    def setUp(self):
        fixtures.SiteTests.setUp(self)
        self.hosting_pin = '1' * 64
        self.hosting_report = self.root / 'hosting.json'
        self.assets = self.root / 'assets'; self.assets.mkdir()
        self.assets_pin = self.value['assetsManifestSha256']
        self.journal = self.root / 'journals' / '0.1.4'
        self.client = Mock()
        self.pointer = {'id': 1, 'tag': 'embedded-v0.1.3'}
        self.target = {'id': 2, 'tag': 'v0.1.4'}
        self.client.get_latest.side_effect = lambda: {'id': self.pointer['id'], 'tag_name': self.pointer['tag'], 'draft': False, 'prerelease': False}
        self.client.promote_latest.side_effect = self.promote
        self.numbered = SimpleNamespace(site=self.site, site_pin=self.site_pin, report=self.root / 'numbered-report',
            report_pin='2' * 64, receipt=self.root / 'numbered-receipt', verify=Mock(return_value={'sourceCommit': 'a' * 40}))
        self.latest = SimpleNamespace(site=self.root / 'latest-site', site_pin='3' * 64,
            report=self.root / 'latest-report', report_pin='4' * 64, receipt=self.root / 'latest-receipt',
            verify=Mock(return_value={'sourceCommit': 'a' * 40, 'runId': 17, 'deploymentId': 18}))
        self.manifest_bytes = b'latest manifest'
        self.latest.site_pin = sha256(self.manifest_bytes).hexdigest()
        self.approval = self.root / 'latest-approval.json'
        self.approval.write_bytes(encoded(closeout.approval_value(self.value, self.activation_pin, self.numbered, self.hosting_pin)))
        self.approval_pin = sha256(self.approval.read_bytes()).hexdigest()
        self.hosting_check = self.enterContext(patch.object(closeout, 'verify_hosting'))
        self.numbered_report = self.enterContext(patch.object(closeout, 'verify_report'))
        self.published = Mock()
        self.published.verify_published.return_value = {'releaseId': 2, 'tag': 'v0.1.4', 'sourceCommit': 'c' * 40}
        self.enterContext(patch.object(closeout, 'GitHubPublication', return_value=self.published))

    def promote(self, identifier):
        self.assertEqual(identifier, 2)
        self.pointer = self.target.copy()

    def execute(self, **options):
        return closeout.promote_github(self.activation, self.activation_pin, self.numbered, self.latest,
            self.approval, self.approval_pin, self.assets, self.assets_pin, self.journal,
            self.hosting_report, self.hosting_pin, github=self.client, fetch=lambda path: self.manifest_bytes, **options)

    def test_editorial_expectation_reaches_published_verification(self):
        body = object()
        self.execute(body=body)
        self.published.verify_published.assert_called_with(body=body)

    def test_verified_website_precedes_github_and_resume_does_not_repeat_mutation(self):
        calls = []
        self.latest.verify.side_effect = lambda *a, **kw: calls.append('website') or {'sourceCommit': 'a' * 40}
        self.client.promote_latest.side_effect = lambda identifier: calls.append('github') or self.promote(identifier)
        self.assertFalse(self.execute()['releaseReady'])
        self.execute()
        self.assertEqual(calls, ['website', 'github', 'website'])
        self.client.promote_latest.assert_called_once_with(2)

    def test_latest_allows_previous_pointer_until_successful_write_is_visible(self):
        previous = {'id': 1, 'tag_name': 'embedded-v0.1.3', 'draft': False, 'prerelease': False}
        target = dict(previous, id=2, tag_name='v0.1.4')
        self.client.get_latest.side_effect = [previous, previous, previous, target]
        with patch('time.sleep') as sleep:
            self.assertEqual(self.execute()['status'], 'latest-promoted')
        self.assertEqual(sleep.call_count, 2)
        self.client.promote_latest.assert_called_once_with(2)

    def test_latest_visibility_timeout_keeps_intent_and_never_repeats_write(self):
        previous = {'id': 1, 'tag_name': 'embedded-v0.1.3', 'draft': False, 'prerelease': False}
        self.client.get_latest.side_effect = None
        self.client.get_latest.return_value = previous
        with patch('time.sleep') as sleep:
            with self.assertRaisesRegex(ValueError, 'not visible'):
                self.execute()
            self.assertEqual(self.client.get_latest.call_count, 6)
            self.assertEqual(sleep.call_count, 4)
            with self.assertRaisesRegex(ValueError, 'Ambiguous'):
                self.execute()
        self.client.promote_latest.assert_called_once_with(2)
        self.assertTrue((self.journal / 'github-latest.intent.json').exists())
        self.assertFalse((self.journal / 'github-latest.result.json').exists())
        self.client.get_latest.return_value = dict(previous, id=2, tag_name='v0.1.4')
        self.assertEqual(self.execute()['status'], 'latest-promoted')
        self.client.promote_latest.assert_called_once_with(2)

    def test_latest_conflict_after_write_is_not_polled_away(self):
        previous = {'id': 1, 'tag_name': 'embedded-v0.1.3', 'draft': False, 'prerelease': False}
        self.client.get_latest.side_effect = [previous, dict(previous, id=9, tag_name='v0.1.5')]
        with patch('time.sleep') as sleep, self.assertRaisesRegex(ValueError, 'outcome is not confirmed'):
            self.execute()
        sleep.assert_not_called()
        self.assertEqual(self.client.get_latest.call_count, 2)
        self.client.promote_latest.assert_called_once_with(2)
        self.assertFalse((self.journal / 'github-latest.result.json').exists())

    def test_invalid_or_failed_latest_observation_stops_without_retry(self):
        previous = {'id': 1, 'tag_name': 'embedded-v0.1.3', 'draft': False, 'prerelease': False}
        for name, outcome, error in (('invalid', {}, ValueError), ('transport', TimeoutError('read failed'), TimeoutError)):
            with self.subTest(name=name):
                self.journal = self.root / 'journals' / name
                self.client.get_latest.side_effect = [previous, outcome]
                self.client.promote_latest.reset_mock()
                with patch('time.sleep') as sleep, self.assertRaises(error):
                    self.execute()
                sleep.assert_not_called()
                self.client.promote_latest.assert_called_once_with(2)
                self.assertFalse((self.journal / 'github-latest.result.json').exists())

    def test_failed_website_or_hosting_qualification_prevents_any_latest_mutation(self):
        self.latest.verify.side_effect = ValueError('public files differ')
        with self.assertRaisesRegex(ValueError, 'public files'):
            self.execute()
        self.client.promote_latest.assert_not_called()
        self.latest.verify.side_effect = None
        self.hosting_check.side_effect = ValueError('different deployment tools')
        with self.assertRaisesRegex(ValueError, 'different deployment tools'):
            self.execute()
        self.client.promote_latest.assert_not_called()
        self.assertFalse((self.journal / 'github-latest.intent.json').exists())

    def test_successful_ambiguous_mutation_reconciles_without_repeating(self):
        def uncertain(identifier):
            self.promote(identifier)
            raise TimeoutError('lost response')
        self.client.promote_latest.side_effect = uncertain
        with self.assertRaises(TimeoutError):
            self.execute()
        self.assertEqual(self.execute()['status'], 'latest-promoted')
        self.client.promote_latest.assert_called_once()

    def test_absent_ambiguous_outcome_and_newer_pointer_never_retry(self):
        self.client.promote_latest.side_effect = TimeoutError('no observed outcome')
        with self.assertRaises(TimeoutError):
            self.execute()
        with self.assertRaisesRegex(ValueError, 'Ambiguous'):
            self.execute()
        self.pointer = {'id': 9, 'tag': 'v0.1.5'}
        with self.assertRaisesRegex(ValueError, 'refusing stale'):
            self.execute()
        self.client.promote_latest.assert_called_once()

    def test_target_observed_without_our_intent_requires_reconciliation(self):
        self.pointer = self.target.copy()
        with self.assertRaisesRegex(ValueError, 'outside this journal'):
            self.execute()
        self.client.promote_latest.assert_not_called()

    def test_existing_approval_must_have_the_bytes_its_pin_names(self):
        self.approval.write_text(self.approval.read_text() + ' ')
        with self.assertRaisesRegex(ValueError, 'Existing latest approval differs'):
            closeout.prepare_latest(self.activation, self.activation_pin, self.numbered, self.approval,
                self.hosting_report, self.hosting_pin, github=self.client)

    def test_closeout_requires_completed_promotion_then_rechecks_both_pointers(self):
        args = (self.activation, self.activation_pin, self.numbered, self.latest, self.approval,
                self.approval_pin, self.assets, self.assets_pin, self.journal, self.hosting_report, self.hosting_pin)
        with self.assertRaisesRegex(ValueError, 'Complete latest'):
            closeout.complete(*args, github=self.client)
        self.execute()
        result = closeout.complete(*args, github=self.client, fetch=lambda path: self.manifest_bytes)
        self.assertTrue(result['releaseReady'])
        self.assertEqual(result['status'], 'complete')
        self.client.promote_latest.assert_called_once()
        self.pointer = {'id': 9, 'tag': 'v0.1.5'}
        with self.assertRaisesRegex(ValueError, 'refusing stale'):
            closeout.complete(*args, github=self.client, fetch=lambda path: self.manifest_bytes)

    def test_closeout_missing_or_changed_intent_never_starts_a_mutation(self):
        self.execute()
        self.client.promote_latest.reset_mock()
        self.pointer = {'id': 1, 'tag': 'embedded-v0.1.3'}
        marker = self.journal / 'github-latest.intent.json'
        marker.unlink()
        args = (self.activation, self.activation_pin, self.numbered, self.latest, self.approval,
                self.approval_pin, self.assets, self.assets_pin, self.journal, self.hosting_report, self.hosting_pin)
        with self.assertRaises(FileNotFoundError):
            closeout.complete(*args, github=self.client, fetch=lambda path: self.manifest_bytes)
        self.assertFalse(marker.exists())
        marker.write_bytes(encoded({'wrong': 'intent'}))
        with self.assertRaisesRegex(ValueError, 'matching completed promotion intent'):
            closeout.complete(*args, github=self.client, fetch=lambda path: self.manifest_bytes)
        self.client.promote_latest.assert_not_called()

    save_manifest = fixtures.SiteTests.save_manifest


if __name__ == '__main__':
    unittest.main()

"""Exercise coordinated publication and latest recovery against in-memory registries."""
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import browser_publication as publication
from browser_closeout import BrowserEvidence
import coordinated_publication as commands
import documentation_closeout as closeout
from release_assets import encoded, pin
import test_documentation_closeout as fixtures
from test_npm_registry import archive


class BrowserPublicationTests(unittest.TestCase):
    save_manifest = fixtures.CloseoutTests.save_manifest
    promote = fixtures.CloseoutTests.promote

    def setUp(self):
        fixtures.CloseoutTests.setUp(self)
        self.target['tag'] = 'v0.1.5'
        self.pointer.update(tag='v0.1.4')
        self.value.update(version='0.1.5', previous={'websiteLatest': '0.1.4', 'githubLatest': self.pointer.copy()})
        self.value['publication']['tag'] = 'v0.1.5'
        self.enterContext(patch.object(closeout, 'activation_value', return_value=self.value))
        self.published.verify_published.return_value['tag'] = 'v0.1.5'
        self.journal = self.root / 'journals/0.1.5'
        self.approval.unlink()
        self.directory = self.root / 'transfer'
        (self.directory / 'downloads').mkdir(parents=True)
        raw = archive()
        name = 'zooglass-browser-0.1.5.tgz'
        (self.directory / 'downloads' / name).write_bytes(raw)
        self.admitted = SimpleNamespace(browser_directory=self.directory, package_sha256=self.value['packageSha256'],
            summary={'version': '0.1.5', 'browser': {'manifestSha256': 'b'*64}})
        manifest = {'version': '0.1.5', 'signedPackageSha256': self.admitted.package_sha256,
                    'files': {name: {'bytes': len(raw), 'sha256': pin(raw)}}}
        self.enterContext(patch('browser_candidate.verify', return_value=manifest))
        self.enterContext(patch('browser_closeout.inspect_admission', return_value=self.admitted))
        self.enterContext(patch('browser_closeout.handoff_path'))
        self.consumer = self.enterContext(patch('public_browser.verify_report', return_value={
            'releaseId': 2, 'version': '0.1.5', 'sourceCommit': self.value['sourceCommit']}))
        self.browser = BrowserEvidence(self.root / 'admission', self.assets, self.root / 'service',
                                       self.root / 'consumer', '9'*64, self.journal)
        self.central = Mock()
        self.central.status.return_value = {'deploymentState': 'PUBLISHED'}
        self.github = Mock()
        self.github.verify_draft.return_value = {'releaseId': 2}
        self.enterContext(patch.object(commands, 'context', return_value=(self.admitted, self.central, self.github)))
        self.enterContext(patch.object(publication, 'verify_remote_report'))
        self.enterContext(patch.object(commands, 'verify_remote_report'))
        self.enterContext(patch.object(publication, 'check_owner'))
        self.enterContext(patch('npm_publication.check_owner'))
        self.terminal = self.enterContext(patch('npm_registry.require_terminal'))
        self.tags = {}
        self.enterContext(patch('npm_registry.observe', side_effect=lambda *_: (self.tags.copy(), bool(self.tags))))
        self.publish = self.enterContext(patch('npm_registry.publish', side_effect=lambda v, raw: self.tags.update(candidate=v)))
        self.latest_write = self.enterContext(patch('npm_registry.promote', side_effect=lambda v: self.tags.update(latest=v)))
        self.plan_pin = publication.preflight(self.admitted, self.assets_pin, self.journal, 'alice')['planSha256']
        self.release = publication.BrowserRelease.load(self.admitted, self.assets_pin, self.journal)
        self.common = (self.browser.request, 'f'*64, self.assets, self.assets_pin, self.journal)
        self.report = self.root / 'central.json'
        self.central_pin = self.value['publication']['centralReportSha256']

    def central_step(self, plan_pin):
        commands.promote_central(*self.common, approved_package_pin=self.admitted.package_sha256,
            approved_bundle_pin='a'*64, approved_deployment_id='deployment', staged_report=self.root / 'staged',
            staged_report_pin='d'*64, approved_plan_pin=plan_pin)

    def npm(self, approval=None):
        return self.release.publish(self.central, self.github, self.report, self.central_pin, approval)

    def publish_candidate(self):
        self.central_step(self.plan_pin)
        self.npm(self.npm()['approvalSha256'])

    def numbered_gate(self):
        self.approval_pin = closeout.prepare_latest(self.activation, self.activation_pin, self.numbered,
            self.approval, self.hosting_report, self.hosting_pin, github=self.client, browser=self.browser)

    def latest_step(self, command=None, approved=None):
        return closeout.complete(self.activation, self.activation_pin, self.numbered, self.latest,
            self.approval, self.approval_pin, self.assets, self.assets_pin, self.journal, self.hosting_report,
            self.hosting_pin, github=self.client, browser=self.browser, fetch=lambda _: self.manifest_bytes,
            npm_operation=command, approved_npm_pin=approved)

    def test_central_requires_approved_plan_and_unchanged_registry(self):
        with self.assertRaisesRegex(ValueError, 'another npm plan'):
            self.central_step('0'*64)
        self.tags.update(latest='0.1.4')
        with self.assertRaisesRegex(ValueError, 'npm state changed'):
            self.central_step(self.plan_pin)
        self.central.promote.assert_not_called()

    def test_registry_requires_public_central_fresh_draft_and_interactive_auth(self):
        self.central_step(self.plan_pin)
        approval = self.npm()['approvalSha256']
        self.central.status.return_value = {'deploymentState': 'PUBLISHING'}
        with self.assertRaisesRegex(ValueError, 'not confirmed'):
            self.npm(approval)
        self.central.status.return_value = {'deploymentState': 'PUBLISHED'}
        self.github.verify_draft.return_value = {'releaseId': 3}
        with self.assertRaisesRegex(ValueError, 'approval differs'):
            self.npm(approval)
        self.terminal.side_effect = ValueError('interactive')
        with self.assertRaisesRegex(ValueError, 'interactive'):
            self.npm(approval)
        self.publish.assert_not_called()
        self.assertFalse((self.journal / 'npm-publish.intent.json').exists())

    def test_registry_drift_blocks_github(self):
        self.publish_candidate()
        self.github.publish.side_effect = lambda registry_check: registry_check({'releaseId': 2})
        self.tags.update(latest='0.1.5')
        with self.assertRaisesRegex(ValueError, 'public npm state'):
            commands.publish_github(*self.common, approved_assets_pin=self.assets_pin,
                public_central_report=self.report, public_central_report_pin=self.central_pin)

    def test_historical_early_latest_requires_the_exact_plan_and_observation(self):
        self.publish_candidate()
        self.tags.update(latest='0.1.5')
        identity, _ = self.release.approved()
        result = self.journal / 'npm-publish.result.json'
        recorded = publication.read_json(result)
        recorded['tags'] = self.tags
        result.write_bytes(encoded(recorded))
        latest = '3'*64
        first = self.journal / 'npm-first-publication.json'
        first.write_bytes(encoded({'observedTags': self.tags, 'planSha256': self.plan_pin,
                                   'placeholderSha256': publication.registry.STUB_SHA256,
                                   'requestedTag': 'candidate'}))
        observed = self.journal / 'npm-latest.observed.json'
        observed.write_bytes(encoded({'operation': 'confirm-existing-npm-latest', 'planSha256': self.plan_pin,
                                      'prerequisitesSha256': latest, 'tags': self.tags,
                                      'approvalSha256': publication.npm.approval_digest('npm-latest', identity, latest)}))
        with self.assertRaises(ValueError):
            self.release.confirm(self.central_pin, 2, latest_pin=latest)
        with patch.object(publication, 'FIRST_PLAN', self.plan_pin):
            self.assertEqual(self.release.confirm(self.central_pin, 2, latest_pin=latest), self.tags)
            with self.assertRaises(ValueError):
                self.release.confirm(self.central_pin, 2, latest_pin='4'*64)
            with self.assertRaises(ValueError):
                self.release.confirm(self.central_pin, 3)
            first.write_bytes(b'{}')
            with self.assertRaises(ValueError):
                self.release.confirm(self.central_pin, 2)
        self.latest_write.assert_not_called()

    def test_observe_only_after_lost_response_never_needs_a_terminal(self):
        self.central_step(self.plan_pin)
        approval = self.npm()['approvalSha256']
        self.publish.side_effect = TimeoutError()
        with self.assertRaises(TimeoutError):
            self.npm(approval)
        self.tags.update(candidate='0.1.5')
        self.terminal.reset_mock()
        self.release.publish(self.central, self.github, self.report, self.central_pin, approval, observe_only=True)
        self.terminal.assert_not_called()
        self.publish.assert_called_once()

    def test_latest_approval_must_leave_consumer_inventory_intact(self):
        self.publish_candidate()
        self.browser.consumer.mkdir()
        self.approval = self.browser.consumer / 'approval.json'
        with self.assertRaisesRegex(ValueError, 'overlap'):
            self.numbered_gate()
        self.assertEqual(list(self.browser.consumer.iterdir()), [])
        self.assertFalse((self.journal / 'browser-latest.json').exists())

    def test_public_evidence_required_before_either_latest_move(self):
        self.publish_candidate()
        self.consumer.side_effect = ValueError('incomplete browser evidence')
        with self.assertRaisesRegex(ValueError, 'incomplete browser'):
            self.numbered_gate()
        self.assertFalse(self.approval.exists())
        self.consumer.side_effect = None
        self.numbered_gate()
        with self.assertRaisesRegex(ValueError, 'Browser evidence'):
            fixtures.CloseoutTests.execute(self)
        self.tags.update(extra='0.1.4')
        with self.assertRaisesRegex(ValueError, 'public npm state'):
            fixtures.CloseoutTests.execute(self, browser=self.browser)
        self.client.promote_latest.assert_not_called()
        self.latest_write.assert_not_called()

    def test_three_pointer_closeout_and_lost_response(self):
        self.publish_candidate()
        self.numbered_gate()
        with self.assertRaisesRegex(ValueError, 'Complete latest'):
            self.latest_step('prepare-npm-latest')
        fixtures.CloseoutTests.execute(self, browser=self.browser)
        approval = self.latest_step('prepare-npm-latest')['approvalSha256']
        with self.assertRaisesRegex(ValueError, 'Missing completed'):
            self.latest_step()
        with self.assertRaisesRegex(ValueError, 'approval differs'):
            self.latest_step('promote-npm-latest', '0'*64)

        def lost(version):
            self.tags.update(latest=version)
            raise TimeoutError()

        self.latest_write.side_effect = lost
        with self.assertRaises(TimeoutError):
            self.latest_step('promote-npm-latest', approval)
        self.latest_step('promote-npm-latest', approval)
        result = self.latest_step()
        self.assertEqual(result['npmLatest'], result['websiteLatest'])
        self.assertEqual(result['githubLatest']['tag'], 'v' + result['npmLatest'])
        self.assertTrue(result['releaseReady'])
        self.tags.clear()
        with self.assertRaisesRegex(ValueError, 'public npm state'):
            self.latest_step()
        self.latest_write.assert_called_once()
        self.publish.assert_called_once()
        self.client.promote_latest.assert_called_once()

if __name__ == '__main__':
    unittest.main()

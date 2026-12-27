"""Ordering and exact consumer evidence before irreversible coordinated commands."""
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import coordinated_publication as commands


class GateTests(unittest.TestCase):
    def setUp(self):
        self.central, self.github = Mock(), Mock()
        self.central.manifest = {'fixture': True}
        self.central.status.return_value = {'deploymentState': 'PUBLISHED'}
        self.admitted = SimpleNamespace(browser_directory=None, package_sha256='a' * 64)
        self.enterContext(patch.object(commands, 'context', return_value=(self.admitted, self.central, self.github)))
        self.args = (Path('request'), 'b' * 64, Path('assets'), 'c' * 64, Path('journal'))

    def promote(self):
        return commands.promote_central(*self.args, approved_package_pin='a' * 64,
            approved_bundle_pin='d' * 64, approved_deployment_id='fixture-id',
            staged_report=Path('staged.json'), staged_report_pin='e' * 64)

    def test_fresh_draft_precedes_existing_staged_consumer_gate(self):
        calls = []
        self.github.verify_draft.side_effect = lambda: calls.append('draft')
        self.central.promote.side_effect = lambda *args: calls.append('central')
        self.promote()
        self.assertEqual(calls, ['draft', 'central'])
        self.central.promote.assert_called_once_with('d' * 64, 'fixture-id', Path('staged.json'), 'e' * 64)

    def test_draft_failure_never_promotes_central(self):
        self.github.verify_draft.side_effect = ValueError('changed remote bytes')
        with self.assertRaisesRegex(ValueError, 'changed remote bytes'):
            self.promote()
        self.central.promote.assert_not_called()

    def test_actual_public_consumer_contract_and_central_state_gate_github(self):
        with patch.object(commands, 'verify_remote_report') as verify:
            commands.publish_github(*self.args, approved_assets_pin='c' * 64,
                public_central_report=Path('public.json'), public_central_report_pin='f' * 64)
            verify.assert_called_once_with(Path('public.json'), 'f' * 64, self.central.manifest, None, 'published')
            self.github.publish.assert_called_once()
        self.github.reset_mock()
        with patch.object(commands, 'verify_remote_report', side_effect=ValueError('fixture-only report')):
            with self.assertRaisesRegex(ValueError, 'fixture-only'):
                commands.publish_github(*self.args, approved_assets_pin='c' * 64,
                    public_central_report=Path('public.json'), public_central_report_pin='f' * 64)
        self.github.publish.assert_not_called()

    def test_unconfirmed_central_or_wrong_approval_never_publishes_github(self):
        with patch.object(commands, 'verify_remote_report'):
            self.central.status.return_value = {'deploymentState': 'PUBLISHING'}
            with self.assertRaisesRegex(ValueError, 'not confirmed'):
                commands.publish_github(*self.args, approved_assets_pin='c' * 64,
                    public_central_report=Path('public.json'), public_central_report_pin='f' * 64)
            with self.assertRaisesRegex(ValueError, 'another asset'):
                commands.publish_github(*self.args, approved_assets_pin='0' * 64,
                    public_central_report=Path('public.json'), public_central_report_pin='f' * 64)
        self.github.publish.assert_not_called()


if __name__ == '__main__':
    unittest.main()

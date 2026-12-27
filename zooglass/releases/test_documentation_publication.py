"""The CLI resolves typed references and gates its only mutation explicitly."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import documentation_publication as cli


class Requests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name).resolve()
        self.ref = {'path': 'evidence', 'sha256': 'a' * 64}
        self.deployment = {'site': self.ref, 'report': self.ref, 'receipt': self.ref,
                           'runId': 1, 'deploymentId': 2}

    def run_request(self, command, body, approval=None):
        raw = json.dumps({'format': 1, 'command': command, **body}).encode()
        request = self.base / 'request.json'
        request.write_bytes(raw)
        return cli.execute(command, request, hashlib.sha256(raw).hexdigest(), approval)

    def test_explicit_revision_is_forwarded_and_rechecked(self):
        body = {'activation': self.ref, 'numbered': self.deployment, 'latest': self.deployment,
                'approval': self.ref, 'assets': self.ref, 'journal': 'journal',
                'hostingReport': self.ref, 'pageRevision': self.ref}
        revision = Mock()
        with patch.object(cli, 'load_revision', return_value=revision), patch.object(cli, 'complete', return_value='done') as run:
            self.assertEqual(self.run_request('closeout', body), 'done')
            self.assertEqual(run.call_args.kwargs, {'body': revision.current})
            revision.recheck.assert_called_once_with()
            revision.separate_outputs.assert_called_once_with(self.base / 'journal')
            revision.recheck.side_effect = ValueError('changed revision')
            with self.assertRaisesRegex(ValueError, 'changed revision'):
                self.run_request('closeout', body)

    def test_unused_revision_is_rejected(self):
        with patch.object(cli, 'verify_public_site') as run:
            with self.assertRaisesRegex(ValueError, 'not used'):
                self.run_request('verify-numbered', {'activation': self.ref, 'site': self.ref,
                    'output': 'report', 'pageRevision': self.ref})
            run.assert_not_called()

    def test_public_verification_paths_and_stage(self):
        with patch.object(cli, 'verify_public_site', return_value='verified') as run:
            self.assertEqual(self.run_request('verify-numbered', {
                'activation': self.ref, 'site': self.ref, 'output': 'reports/result.json'}), 'verified')
        self.assertEqual(run.call_args.args, (self.base / 'evidence', 'a' * 64,
            self.base / 'evidence', 'a' * 64, 'numbered', self.base / 'reports/result.json'))

    def test_mutation_requires_exact_explicit_approval(self):
        body = {'activation': self.ref, 'numbered': self.deployment, 'latest': self.deployment,
                'approval': self.ref, 'assets': self.ref, 'journal': 'journal', 'hostingReport': self.ref}
        with patch.object(cli, 'promote_github', return_value='promoted') as run:
            for approval in (None, 'b' * 64):
                with self.assertRaises((ValueError, TypeError)):
                    self.run_request('promote-github-latest', body, approval)
                run.assert_not_called()
            self.assertEqual(self.run_request('promote-github-latest', body, 'a' * 64), 'promoted')
            run.assert_called_once()

    def test_closed_schema_pin_and_types_before_calls(self):
        body = {'activation': self.ref, 'site': self.ref, 'output': 'result.json'}
        with patch.object(cli, 'verify_public_site') as run:
            for change in ({'extra': True}, {'format': True}, {'site': {'path': '/tmp/absolute', 'sha256': 'a' * 64}}):
                with self.assertRaises(ValueError):
                    self.run_request('verify-latest', body | change)
            run.assert_not_called()
        invalid = self.deployment | {'runId': True}
        with self.assertRaises(ValueError):
            cli.deployment(self.base, invalid)
        request = self.base / 'bad.json'
        request.write_text('{}')
        with self.assertRaises(ValueError):
            cli.execute('verify-latest', request, 'a' * 64)

    def test_hosting_and_latest_routing(self):
        with patch.object(cli, 'qualify', return_value='qualified') as run:
            self.assertEqual(self.run_request('qualify-hosting', {'qualification': self.ref,
                'productionSource': 'b' * 40, 'output': 'hosting.json'}), 'qualified')
            self.assertEqual(run.call_args.args[2], 'b' * 40)
        with patch.object(cli, 'prepare_latest', return_value='approval') as run:
            self.assertEqual(self.run_request('prepare-latest', {'activation': self.ref,
                'numbered': self.deployment, 'hostingReport': self.ref, 'output': 'approval.json'}), 'approval')
            self.assertIsInstance(run.call_args.args[2], cli.DeploymentEvidence)
        with patch.object(cli, 'complete', return_value='complete') as run:
            self.assertEqual(self.run_request('closeout', {'activation': self.ref,
                'numbered': self.deployment, 'latest': self.deployment, 'approval': self.ref,
                'assets': self.ref, 'journal': 'journal', 'hostingReport': self.ref}), 'complete')
            run.assert_called_once()

    def test_npm_latest_uses_separate_approval_and_typed_evidence(self):
        browser = {'admission': 'request.json', 'assets': 'assets', 'service': 'service',
                   'consumer': self.ref, 'journal': 'journal'}
        body = {'activation': self.ref, 'numbered': self.deployment, 'latest': self.deployment,
                'approval': self.ref, 'assets': self.ref, 'journal': 'journal',
                'hostingReport': self.ref, 'browser': browser}
        with patch.object(cli, 'complete', return_value='prepared') as run:
            self.run_request('prepare-npm-latest', body)
            self.assertEqual(run.call_args.kwargs['npm_operation'], 'prepare-npm-latest')
            self.assertEqual(run.call_args.kwargs['browser'].consumer_pin, 'a'*64)
            with self.assertRaisesRegex(ValueError, 'npm approval'):
                self.run_request('promote-npm-latest', body)
            run.assert_called_once()

    def test_activation_wires_review_and_prior_authority(self):
        body = {'admission': self.ref, 'assets': self.ref, 'journal': 'journal',
                'publicCentralReport': self.ref, 'publicService': self.ref, 'rendererCommit': 'b' * 40,
                'previous': {'fixture': True}, 'output': 'activation.json', 'handoffReview': self.ref,
                'previousActivation': self.ref}
        with patch.object(cli, 'prepare_activation', return_value='pin') as run:
            self.assertEqual(self.run_request('prepare-activation', body), 'pin')
        self.assertEqual(run.call_args.kwargs, {'handoff_review': self.base / 'evidence',
            'handoff_review_pin': 'a' * 64, 'previous_activation': self.base / 'evidence',
            'previous_activation_pin': 'a' * 64})


if __name__ == '__main__':
    unittest.main()

"""Admission gates and real publisher recovery with a fake Central client; no network."""
from hashlib import sha256
import json
import os
import subprocess
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import Mock, patch

import central_publication as coordinated
import release_bundle
from central import CentralError

DEPLOYMENT = '28570f16-da32-4c14-bd2e-c1acc0782365'
BUNDLE = b'fixed signed fixture bundle'
BUNDLE_PIN = sha256(BUNDLE).hexdigest()
PACKAGE_PIN = 'a' * 64
REQUEST_PIN = 'b' * 64


class CoordinatedPublicationTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.package = self.root / 'package'
        (self.package / 'embedded').mkdir(parents=True)
        (self.package / 'embedded/bundle.zip').write_bytes(BUNDLE)
        self.request = self.root / 'request.json'
        self.journal = self.root / 'journal'
        self.admitted = SimpleNamespace(package=self.package, package_sha256=PACKAGE_PIN,
            keyring=self.root / 'public.asc', fingerprint='F' * 40,
            embedded_manifest_sha256='c' * 64, input_paths=(self.package, self.request),
            summary={'status': 'admitted-for-staging', 'releaseReady': False, 'version': '0.1.4'})
        self.gate = self.enterContext(patch.object(coordinated, 'inspect_admission', return_value=self.admitted))
        manifest = {'bundleSha256': BUNDLE_PIN,
                    'coordinates': {'groupId': 'io.zooglass', 'artifactId': 'zooglass-embedded', 'version': '0.1.4'}}
        self.bundle_manifest = manifest
        self.enterContext(patch('publish.verify_bundle', return_value=manifest))
        self.client = Mock()
        self.client.upload.return_value = DEPLOYMENT
        self.client.status.return_value = {'deploymentId': DEPLOYMENT,
            'deploymentName': 'zooglass-embedded-0.1.4-' + BUNDLE_PIN,
            'deploymentState': 'VALIDATED', 'purls': ['pkg:maven/io.zooglass/zooglass-embedded@0.1.4']}

    def stage(self, package=PACKAGE_PIN, bundle=BUNDLE_PIN):
        return coordinated.stage(self.request, REQUEST_PIN, self.journal, package, bundle, client=self.client)

    def test_browser_release_cannot_stage_through_the_java_only_publisher(self):
        self.admitted.summary['browser'] = {}
        with self.assertRaisesRegex(ValueError, 'Browser publication'):
            coordinated.publication(self.request, REQUEST_PIN, self.journal, client=self.client)
        self.assertFalse(self.journal.exists())

    def test_admitted_package_stages_with_durable_join_and_cannot_reupload(self):
        self.assertEqual(DEPLOYMENT, self.stage()['deploymentId'])
        record = json.loads((self.journal / 'admission.json').read_text())
        self.assertEqual(PACKAGE_PIN, record['packageSha256'])
        self.assertEqual(REQUEST_PIN, record['requestSha256'])
        self.assertFalse(record['admission']['releaseReady'])
        with self.assertRaisesRegex(ValueError, 'already staged'):
            self.stage()
        self.assertEqual(2, self.gate.call_count)
        self.client.upload.assert_called_once()
        self.client.publish.assert_not_called()

    def test_invalid_admission_and_wrong_approvals_cannot_mutate(self):
        self.gate.side_effect = ValueError('mismatched evidence')
        with self.assertRaisesRegex(ValueError, 'mismatched evidence'):
            self.stage()
        self.assertFalse(self.journal.exists())
        self.gate.side_effect = None
        for package, bundle in [('0' * 64, BUNDLE_PIN), (PACKAGE_PIN, '0' * 64)]:
            with self.assertRaisesRegex(ValueError, 'approval names another'):
                self.stage(package, bundle)
        self.assertFalse(self.journal.exists())
        self.client.upload.assert_not_called()

    def test_ambiguous_upload_requires_reconciliation_without_another_upload(self):
        self.client.upload.side_effect = CentralError('upload', 'lost response', ambiguous=True)
        with self.assertRaises(CentralError):
            self.stage()
        with self.assertRaisesRegex(ValueError, 'already attempted'):
            self.stage()
        result = coordinated.reconcile(self.request, REQUEST_PIN, self.journal, DEPLOYMENT, client=self.client)
        self.assertTrue(result['reconciled'])
        self.assertEqual('VALIDATED', coordinated.status(self.request, REQUEST_PIN, self.journal,
                                                        client=self.client)['deploymentState'])
        self.client.upload.assert_called_once()
        self.client.publish.assert_not_called()

    def test_changed_admission_cannot_reuse_the_journal(self):
        self.stage()
        self.admitted.summary = dict(self.admitted.summary, changed=True)
        with self.assertRaisesRegex(ValueError, 'another admission'):
            self.stage()
        self.client.upload.assert_called_once()

    def test_recovery_refuses_another_admission_for_the_same_embedded_bundle(self):
        self.client.upload.side_effect = CentralError('upload', 'lost response', ambiguous=True)
        with self.assertRaises(CentralError):
            self.stage()
        self.admitted.summary = dict(self.admitted.summary, changed=True)
        with self.assertRaisesRegex(ValueError, 'another admission'):
            coordinated.reconcile(self.request, REQUEST_PIN, self.journal, DEPLOYMENT, client=self.client)
        with self.assertRaisesRegex(ValueError, 'another admission'):
            coordinated.status(self.request, REQUEST_PIN, self.journal, client=self.client)
        self.client.status.assert_not_called()
        self.assertFalse((self.journal / 'central/stage.result.json').exists())

    def test_second_signature_verification_keeps_publisher_token_out_of_gpg(self):
        def verify(*args):
            release_bundle.gpg(self.root, '--version')
            return self.bundle_manifest
        with patch('publish.verify_bundle', side_effect=verify), \
                patch.dict(os.environ, {'ZOOGLASS_CENTRAL_TOKEN': 'fixture-not-a-secret',
                                        'ZOOGLASS_GITHUB_TOKEN': 'fixture-github-token'}), \
                patch.object(release_bundle.subprocess, 'run',
                    return_value=subprocess.CompletedProcess([], 0, stdout=b'gpg')) as run:
            self.stage()
            self.assertFalse('ZOOGLASS_CENTRAL_TOKEN' in run.call_args.kwargs.get('env', os.environ),
                             'GPG must not inherit the publisher token')
            self.assertNotIn('ZOOGLASS_GITHUB_TOKEN', run.call_args.kwargs['env'])
            self.assertEqual(os.environ['ZOOGLASS_CENTRAL_TOKEN'], 'fixture-not-a-secret')
            self.assertEqual(os.environ['ZOOGLASS_GITHUB_TOKEN'], 'fixture-github-token')
        self.client.upload.assert_called_once()

    def test_journal_cannot_modify_signed_input(self):
        self.journal = self.package / 'journal'
        with self.assertRaisesRegex(ValueError, 'separate'):
            self.stage()
        self.assertFalse(self.journal.exists())


if __name__ == '__main__':
    unittest.main()

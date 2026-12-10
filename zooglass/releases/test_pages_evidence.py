"""Actual Pages metadata joins using controlled API observations."""
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
from io import BytesIO
from zipfile import ZipFile
import tempfile
import unittest
from unittest.mock import Mock

from release_assets import encoded
from pages_evidence import verify_deployment, REPOSITORY, WORKFLOW


class PagesTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.receipt = self.root / 'receipt.json'
        manifest = encoded({'files': {}})
        self.site_pin = sha256(manifest).hexdigest()
        buffer = BytesIO()
        with ZipFile(buffer, 'w') as archive:
            archive.writestr('site-deployment.json', manifest)
        self.archive = buffer.getvalue()
        self.receipt_value = {'format': 1, 'purpose': 'website-deployment-artifact',
            'sourceCommit': 'a' * 40, 'contentSourceCommit': 'b' * 40, 'archiveSha256': sha256(self.archive).hexdigest(),
            'siteManifestSha256': self.site_pin, 'activationSha256': 'e' * 64, 'stage': 'numbered', 'latestComplete': None}
        self.receipt.write_bytes(encoded(self.receipt_value))
        self.pin = sha256(self.receipt.read_bytes()).hexdigest()
        self.client = Mock()
        self.client.jobs.return_value = {'total_count': 1, 'jobs': [{'name': 'deploy', 'conclusion': 'success'}]}
        self.client.recovery.return_value = (self.archive, self.receipt_value, {'id': 25, 'sha256': 'f' * 64})
        self.client.run.return_value = {'id': 17, 'status': 'completed', 'conclusion': 'success',
            'repository': {'full_name': REPOSITORY}, 'path': WORKFLOW, 'head_branch': 'main', 'head_sha': 'a' * 40}
        self.client.deployment.return_value = {'id': 18, 'sha': 'a' * 40, 'ref': 'main', 'environment': 'github-pages'}
        self.client.statuses.return_value = [{'state': 'success', 'environment_url': 'https://zooglass.io/',
            'log_url': 'https://github.com/' + REPOSITORY + '/actions/runs/17/job/19'}]

    def verify(self):
        return verify_deployment(self.receipt, self.pin, 17, 18, self.site_pin, 'e' * 64, 'numbered', None, client=self.client)

    def test_successful_run_and_actual_pages_deployment_join_to_artifact(self):
        value = self.verify()
        self.assertEqual(value['runId'], 17)
        self.assertEqual(value['contentSourceCommit'], 'b' * 40)
        self.assertEqual(value['sourceCommit'], 'a' * 40)

    def test_unrelated_run_or_deployment_cannot_substitute(self):
        baseline = deepcopy(self.client.run.return_value)
        for key, value in [('head_sha', 'f' * 40), ('head_branch', 'feature/test'), ('conclusion', 'failure'), ('path', 'other.yml')]:
            with self.subTest(key=key):
                self.client.run.return_value = baseline | {key: value}
                with self.assertRaises(ValueError): self.verify()
        self.client.run.return_value = baseline
        self.client.statuses.return_value[0]['log_url'] = 'https://github.com/' + REPOSITORY + '/actions/runs/99/job/19'
        with self.assertRaisesRegex(ValueError, 'expected run'): self.verify()

    def test_local_receipt_from_same_source_cannot_replace_actual_run_artifact(self):
        self.client.recovery.return_value = (self.archive, self.receipt_value | {'archiveSha256': '0' * 64},
                                             {'id': 25, 'sha256': 'f' * 64})
        with self.assertRaisesRegex(ValueError, 'actual run artifact'):
            self.verify()
        self.client.recovery.return_value = (self.archive, self.receipt_value, {'id': 25, 'sha256': 'f' * 64})
        self.client.jobs.return_value['jobs'][0]['conclusion'] = 'skipped'
        with self.assertRaisesRegex(ValueError, 'job did not succeed'):
            self.verify()

    def test_wrong_stage_or_latest_or_receipt_pin_is_rejected(self):
        with self.assertRaises(ValueError):
            verify_deployment(self.receipt, self.pin, 17, 18, self.site_pin, 'e' * 64, 'latest', '0.1.4', client=self.client)
        with self.assertRaises(ValueError):
            verify_deployment(self.receipt, '0' * 64, 17, 18, self.site_pin, 'e' * 64, 'numbered', None, client=self.client)


if __name__ == '__main__':
    unittest.main()

"""Whole-site public verification contracts without network or service builds."""
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch
import tempfile
import unittest

from release_assets import encoded
import site_evidence as evidence


class SiteTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.site = self.root / 'site'
        self.site.mkdir()
        self.activation = self.root / 'activation.json'
        entry = {'version': '0.1.4', 'bundle': 'editions/0.1.4/content.zip', 'sha256': 'b' * 64,
                 'sourceCommit': 'c' * 40, 'guideSourceCommit': 'c' * 40, 'documentationRevision': 1,
                 'sourceReferences': [], 'javadocSha256': sha256(b'original API').hexdigest()}
        self.value = {'format': 1, 'purpose': 'documentation-release-activation', 'version': '0.1.4',
            'sourceCommit': 'c' * 40, 'packageSha256': 'd' * 64, 'assetsManifestSha256': 'e' * 64,
            'admissionRequestSha256': 'f' * 64,
            'publication': {'repository': 'sproates/zooglass', 'releaseId': 2, 'tag': 'v0.1.4',
                'publishedAt': '2026-12-10T12:00:00Z', 'centralReportSha256': 'a' * 64,
                'serviceReportSha256': 'b' * 64, 'releaseIndexSha256': 'c' * 64},
            'website': {'repository': 'sproates/zooglass-website', 'rendererCommit': 'a' * 40},
            'previous': {'websiteLatest': None, 'githubLatest': {'id': 1, 'tag': 'embedded-v0.1.3'}},
            'previousActivationSha256': None, 'retainedPublications': {},
            'documentation': {'handoffSha256': 'd' * 64, 'reviewSha256': 'e' * 64, 'editions': [entry]}}
        self.activation.write_bytes(encoded(self.value))
        self.activation_pin = sha256(self.activation.read_bytes()).hexdigest()
        files = {'index.html': b'<a href="/documentation/0.1.4/">Docs</a>',
                 'documentation/0.1.4/index.html': b'<h1>ZooGlass 0.1.4</h1>',
                 'documentation/0.1.4/original-javadoc.jar': b'original API'}
        docs = {'format': 2, 'preview': False, 'activationSha256': self.activation_pin,
                'rendererCommit': 'a' * 40, 'stage': 'numbered', 'latestComplete': None,
                'editions': {'0.1.4': {'bundleSha256': 'b' * 64,
                    'originalJavadocSha256': sha256(b'original API').hexdigest()}}}
        files['documentation-deployment.json'] = encoded(docs)
        for name, raw in files.items():
            path = self.site / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(raw)
        self.manifest = {'format': 1, 'baseUrl': evidence.BASE, 'rendererCommit': 'a' * 40,
            'activationSha256': self.activation_pin, 'stage': 'numbered', 'latestComplete': None,
            'files': {name: sha256(raw).hexdigest() for name, raw in files.items()}}
        self.save_manifest()
        self.report = self.root / 'public-report.json'
        self.fetch = lambda path: (self.site / path).read_bytes()

    def save_manifest(self):
        raw = encoded(self.manifest)
        (self.site / evidence.MANIFEST).write_bytes(raw)
        self.site_pin = sha256(raw).hexdigest()

    def verify(self, fetch=None):
        return evidence.verify_public_site(self.site, self.site_pin, self.activation, self.activation_pin,
                                            'numbered', self.report, fetch=fetch or self.fetch)

    def test_all_public_bytes_and_original_javadoc_are_checked(self):
        fetched = []
        def fetch(path):
            fetched.append(path)
            return self.fetch(path)
        result = self.verify(fetch)
        self.assertEqual(result['status'], 'passed')
        self.assertEqual(fetched.count(evidence.MANIFEST), 2)
        self.assertEqual(set(fetched), set(self.manifest['files']) | {evidence.MANIFEST})
        report_pin = sha256(self.report.read_bytes()).hexdigest()
        self.assertEqual(evidence.verify_report(self.report, report_pin, self.site, self.site_pin,
                         self.activation, self.activation_pin, 'numbered'), result)

    def test_changed_public_file_keeps_failed_report(self):
        def fetch(path):
            return b'changed' if path.endswith('original-javadoc.jar') else self.fetch(path)
        with self.assertRaisesRegex(ValueError, 'file differs'):
            self.verify(fetch)
        self.assertEqual(evidence.decode(self.report.read_bytes())['status'], 'failed')

    def test_manifest_switch_during_scan_is_rejected(self):
        calls = 0
        def fetch(path):
            nonlocal calls
            if path == evidence.MANIFEST:
                calls += 1
                if calls == 2:
                    return b'new deployment'
            return self.fetch(path)
        with self.assertRaisesRegex(ValueError, 'changed during'):
            self.verify(fetch)

    def test_rehashed_wrong_stage_original_api_or_extra_local_file_cannot_qualify(self):
        original = deepcopy(self.manifest)
        for mutation in ('stage', 'api', 'extra'):
            with self.subTest(mutation=mutation):
                self.manifest = deepcopy(original)
                if mutation == 'stage':
                    self.manifest['latestComplete'] = '0.1.4'
                elif mutation == 'api':
                    self.manifest['files']['documentation/0.1.4/original-javadoc.jar'] = 'f' * 64
                else:
                    (self.site / 'unexpected').write_text('extra')
                self.save_manifest()
                with self.assertRaises(ValueError):
                    self.verify()
        self.assertFalse(self.report.exists())

    def test_undeclared_oversized_file_is_rejected_before_hashing(self):
        with (self.site / 'unexpected').open('wb') as stream:
            stream.truncate(evidence.MAX_FILE + 1)
        with patch.object(evidence, 'file_digest', side_effect=AssertionError('Must not hash undeclared file')):
            with self.assertRaisesRegex(ValueError, 'exceeds verification bound'):
                self.verify()
        self.assertFalse(self.report.exists())

    def test_incomplete_report_cannot_be_rehashed_into_success(self):
        report = self.verify()
        report['files'].pop('index.html')
        self.report.write_bytes(encoded(report))
        with self.assertRaisesRegex(ValueError, 'incomplete'):
            evidence.verify_report(self.report, sha256(self.report.read_bytes()).hexdigest(), self.site,
                self.site_pin, self.activation, self.activation_pin, 'numbered')


if __name__ == '__main__':
    unittest.main()

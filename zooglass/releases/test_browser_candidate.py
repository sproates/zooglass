"""Offline negative controls for the disposable browser transfer and evidence."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import browser_candidate as browser
import browser_qualification as checks
from compatibility_manifest import digest, write_json


class BrowserTransfer(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.folder = self.root / 'transfer'
        downloads = self.folder / 'downloads'
        downloads.mkdir(parents=True)
        self.version = '0.1.4'
        sums = []
        for name in browser.filenames(self.version):
            path = downloads / name
            path.write_bytes(name.encode())
            sums.append(f'{digest(path)}  {name}\n')
        (downloads / 'SHA256SUMS').write_bytes(''.join(sums).encode())
        for file in ('public-key.asc', 'service.jar', 'manifest.json.asc'):
            (self.folder / file).write_text(file)
        self.manifest = self.folder / 'manifest.json'
        self.value = {
            'format': 1, 'purpose': 'browser-rehearsal-only', 'releaseReady': False,
            'package': '@zooglass/browser', 'version': self.version, 'tag': 'v0.1.4',
            'signedPackageSha256': '1' * 64, 'combinedManifestSha256': '2' * 64,
            'sourceCommit': '3' * 40, 'primaryFingerprint': 'A' * 40,
            'keySha256': digest(self.folder / 'public-key.asc'),
            'serviceSha256': digest(self.folder / 'service.jar'),
            'files': browser.payload(downloads, self.version),
        }
        write_json(self.manifest, self.value)
        self.pin = digest(self.manifest)

    def test_release_verification_refuses_old_versions_and_disposable_purpose(self):
        with self.assertRaisesRegex(ValueError, 'No public browser'):
            browser.verify(self.folder, self.pin, purpose=browser.RELEASE)
        write_json(self.manifest, {**self.value, 'version': '0.1.5', 'tag': 'v0.1.5'})
        with self.assertRaisesRegex(ValueError, 'Invalid browser candidate'):
            browser.verify(self.folder, digest(self.manifest), purpose=browser.RELEASE)

    def test_verification_uses_external_pin_signature_and_service_identity(self):
        with patch.object(browser, 'verifier') as verifier, patch.object(browser, 'verify_service') as service:
            with self.assertRaises(ValueError):
                browser.verify(self.folder, '0' * 64)
            verifier.assert_not_called()
            self.assertEqual(browser.verify(self.folder, self.pin), self.value)
            verifier.assert_called_once_with(self.folder / 'public-key.asc', 'A' * 40)
            signature = verifier.return_value.__enter__.return_value
            signature.assert_called_once_with(self.manifest)
            service.assert_called_once_with(self.folder / 'service.jar', self.version, '3' * 40)
            signature.side_effect = ValueError('Bad signature')
            with self.assertRaisesRegex(ValueError, 'Bad signature'):
                browser.verify(self.folder, self.pin)

    def test_changed_or_additional_files_fail_before_execution(self):
        with patch.object(checks, 'run_checks') as run:
            for path in [*self.folder.rglob('*'), self.folder / 'extra']:
                if path.is_dir():
                    continue
                with self.subTest(file=path.name):
                    original = path.read_bytes() if path.exists() else None
                    path.write_bytes(b'changed')
                    with self.assertRaises(ValueError):
                        checks.qualify(self.folder, self.pin, self.root / 'missing', self.root / 'out')
                    if original is None:
                        path.unlink()
                    else:
                        path.write_bytes(original)
            run.assert_not_called()

    def test_rehearsal_cannot_claim_publication_or_change_version(self):
        for field, value in [('releaseReady', True), ('purpose', 'published'), ('tag', 'v0.1.5')]:
            with self.subTest(field=field):
                write_json(self.manifest, {**self.value, field: value})
                with self.assertRaises(ValueError):
                    browser.verify(self.folder, digest(self.manifest))

    def test_wrong_source_or_baseline_never_launches_consumer(self):
        with patch.object(checks, 'verify', return_value=self.value), \
                patch.object(checks, 'source_identity') as identity, patch.object(checks, 'run_checks') as run:
            for commit in ['4' * 40, self.value['sourceCommit']]:
                identity.return_value = {'commit': commit}
                with self.assertRaises(ValueError):
                    checks.qualify(self.folder, self.pin, self.folder / 'service.jar', self.root / 'out')
            run.assert_not_called()

    def test_changed_source_during_run_discards_output(self):
        first = {'commit': self.value['sourceCommit']}
        with patch.object(checks, 'verify', return_value=self.value), \
                patch.object(checks, 'source_identity', side_effect=[first, {'commit': '4' * 40}]), \
                patch.object(checks, 'require_jar'), patch.object(checks, 'run_checks') as run:
            with self.assertRaisesRegex(ValueError, 'changed during qualification'):
                checks.qualify(self.folder, self.pin, self.root / 'prior', self.root / 'out')
            run.assert_called_once()
            self.assertFalse((self.root / 'out').exists())


if __name__ == '__main__':
    unittest.main()

"""Full admission-to-assets boundary with fixture signatures and upstream reports."""
from hashlib import sha256
import json
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from test_admission import BrowserFixture
import browser_candidate
import github_publication
import release_assets as assets


class BrowserAssetTests(BrowserFixture):
    def setUp(self):
        super().setUp()
        self.output = self.root / 'assets'
        self.write('package/embedded/manifest.json', {'coordinates': {'version': '0.1.5'}, 'bundleSha256': self.pin})
        self.handoff = self.root / 'handoff'
        bundle = self.handoff / self.edition['bundle']
        with ZipFile(bundle) as archive:
            (bundle.parent / 'manifest.json').write_bytes(archive.read('manifest.json'))
        (bundle.parent / 'SHA256SUMS').write_text(self.edition['sha256'] + '  content.zip\n')
        self.enterContext(patch.object(assets, 'verify_package', return_value=self.signed))
        self.verify = self.enterContext(patch.object(browser_candidate, 'verify', return_value=self.transfer))
        self.admitted = self.inspect()

    def freeze(self):
        return assets.prepare_assets(self.admitted, self.handoff, self.output)

    def test_exact_inventory_index_and_resume(self):
        pin = self.freeze()
        self.assertEqual(pin, self.freeze())
        manifest = assets.verify_assets(self.admitted, self.handoff, self.output, pin)
        index = json.loads((self.output / 'release-index.json').read_text())
        self.assertEqual(2, manifest['format'])
        self.assertEqual(2, index['format'])
        self.assertEqual(set(manifest['files']), set(index['assets']) | {'release-index.json'})
        self.assertEqual('@zooglass/browser', index['browser']['package'])
        names = {'manifest': 'manifest.json', 'signature': 'manifest.json.asc',
                 'static': 'downloads/zooglass-browser-0.1.5.zip', 'tarball': 'downloads/zooglass-browser-0.1.5.tgz'}
        for field, source in names.items():
            name = index['browser'][field]
            raw = (self.root / 'browser' / source).read_bytes()
            self.assertEqual(raw, (self.output / name).read_bytes())
            self.assertEqual({'size': len(raw), 'sha256': sha256(raw).hexdigest(),
                              'url': 'https://github.com/sproates/zooglass/releases/download/v0.1.5/' + name},
                             index['assets'][name])
        self.verify.assert_called_with(self.root / 'browser', self.report['browserManifestSha256'],
                                       purpose='browser-release-candidate')
        self.assertNotIn(str(self.root), json.dumps(index))

    def test_reject_changed_inputs_before_output(self):
        for source in ('manifest.json', 'manifest.json.asc', *('downloads/' + n for n in self.transfer['files'])):
            path = self.root / 'browser' / source
            original = path.read_bytes()
            path.write_bytes(b'changed')
            with self.subTest(source=source), self.assertRaises(ValueError):
                self.freeze()
            self.assertFalse(self.output.exists())
            path.write_bytes(original)

    def test_mixed_browser_or_changed_signing_key_cannot_be_collected(self):
        for field in ('signedPackageSha256', 'serviceSha256', 'combinedManifestSha256', 'keySha256',
                      'sourceCommit', 'version', 'primaryFingerprint', 'package'):
            with self.subTest(field=field), patch.dict(self.transfer, {field: 'changed'}):
                with self.assertRaisesRegex(ValueError, 'Browser inventory'):
                    self.freeze()
        self.verify.side_effect = ValueError('bad detached signature')
        with self.assertRaisesRegex(ValueError, 'bad detached signature'):
            self.freeze()

    def test_changed_output_or_missing_browser_evidence_cannot_resume(self):
        self.freeze()
        (self.output / 'zooglass-browser-0.1.5.tgz').write_bytes(b'other')
        with self.assertRaisesRegex(ValueError, 'asset changed'):
            self.freeze()
        del self.admitted.summary['browser']
        with self.assertRaisesRegex(ValueError, 'inventory'):
            self.freeze()

    def test_browser_draft_rechecks_npm_after_verifying_remote_bytes(self):
        from test_github_publication import GitHubFixture
        client = GitHubFixture()
        publisher = github_publication.GitHubPublication(
            self.output, self.freeze(), self.root / 'journal', client=client, browser=True)
        publisher.prepare_draft()
        with self.assertRaisesRegex(ValueError, 'Missing npm'):
            publisher.publish()

        def refuse(draft):
            self.assertEqual(set(draft['assets']), set(client.assets))
            raise ValueError('npm drift')

        with self.assertRaisesRegex(ValueError, 'npm drift'):
            publisher.publish(registry_check=refuse)
        self.assertNotIn('publish', client.calls)
        self.assertFalse((self.root / 'journal/publish.intent.json').exists())
        publisher.publish(registry_check=lambda draft: self.assertTrue(draft['draft']))
        self.assertEqual(client.calls.count('publish'), 1)

    def test_java_only_publisher_rejects_even_downgraded_manifest_before_client_creation(self):
        pin = self.freeze()
        with patch.object(github_publication, 'GitHubClient') as client:
            with self.assertRaises(ValueError):
                github_publication.GitHubPublication(self.output, pin, self.root / 'journal')
            manifest = json.loads((self.output / 'manifest.json').read_text())
            downgraded = self.write('assets/manifest.json', manifest | {'format': 1})
            with self.assertRaisesRegex(ValueError, 'not enabled'):
                github_publication.GitHubPublication(self.output, downgraded, self.root / 'journal')
            client.assert_not_called()


if __name__ == '__main__':
    unittest.main()

"""Asset preparation contracts with explicit fixture package verification; no signing."""
from io import BytesIO
import json
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

import release_assets as assets


class AssetTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.package = self.root / 'package'
        self.handoff = self.root / 'handoff'
        self.output = self.root / 'assets'
        version = '0.1.4'
        files = {'manifest.json': b'outer fixture', 'manifest.json.asc': b'signature',
                 'embedded/manifest.json': assets.encoded({'coordinates': {'version': version}, 'bundleSha256': 'e' * 64}),
                 'embedded/evidence/release-notes.md': b'# ZooGlass 0.1.4\nNotes',
                 'embedded/evidence/public-key.asc': b'public fixture key',
                 'service/SHA256SUMS': b'checksums', 'service/SHA256SUMS.asc': b'signature',
                 'service/zooglass-0.1.4.jar': b'jar', 'service/zooglass-0.1.4-service.zip': b'archive',
                 'service/zooglass-0.1.4-distribution.json': b'{}'}
        for name, raw in files.items():
            target = self.package / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(raw)
        doc = self.handoff / 'editions/0.1.4/content.zip'
        doc.parent.mkdir(parents=True)
        with ZipFile(doc, 'w') as bundle:
            bundle.writestr('manifest.json', b'{"fixture":true}')
        (doc.parent / 'manifest.json').write_bytes(b'{"fixture":true}')
        (doc.parent / 'SHA256SUMS').write_text(assets.pin(doc.read_bytes()) + '  content.zip\n')
        entry = {'version': version, 'bundle': 'editions/0.1.4/content.zip', 'sha256': assets.pin(doc.read_bytes()),
                 'guideSourceCommit': 'f' * 40, 'documentationRevision': 9}
        handoff_raw = assets.encoded({'editions': [entry]})
        (self.handoff / 'handoff.json').write_bytes(handoff_raw)
        self.admitted = SimpleNamespace(package=self.package, package_sha256='b' * 64,
            keyring=self.root / 'keyring', fingerprint='C' * 40, input_paths=(self.package, self.handoff),
            summary={'version': version, 'sourceCommit': 'a' * 40,
                     'documentation': {'handoffSha256': assets.pin(handoff_raw), 'bundleSha256': entry['sha256']},
                     'releaseNotesSha256': assets.pin(files['embedded/evidence/release-notes.md'])})
        self.enterContext(patch.object(assets, 'verify_package', return_value={'version': version, 'sourceCommit': 'a' * 40}))

    def prepare(self):
        return assets.prepare_assets(self.admitted, self.handoff, self.output)

    def test_browser_release_cannot_silently_omit_the_downloads(self):
        self.admitted.summary['browser'] = {}
        with self.assertRaisesRegex(ValueError, 'Browser publication'):
            self.prepare()
        self.assertFalse(self.output.exists())

    def test_deterministic_resumable_assets_and_closed_package_archive(self):
        first = self.prepare()
        self.assertEqual(first, self.prepare())
        value = assets.verify_assets(self.admitted, self.handoff, self.output, first)
        self.assertIn('release-index.json', value['files'])
        archive = self.output / 'zooglass-0.1.4-release-package.zip'
        with ZipFile(archive) as zipped:
            self.assertEqual(set(zipped.namelist()), set(assets.inventory(self.package)))
            for name in zipped.namelist():
                self.assertEqual(zipped.read(name), (self.package / name).read_bytes())
        index = json.loads((self.output / 'release-index.json').read_text())
        self.assertNotIn('release-index.json', index['assets'])
        self.assertEqual('a' * 40, index['sourceCommit'])
        for name, item in index['assets'].items():
            self.assertEqual(f'https://github.com/sproates/zooglass/releases/download/v0.1.4/{name}', item['url'])
        self.assertEqual((self.handoff / 'editions/0.1.4/content.zip').read_bytes(),
                         (self.output / 'zooglass-0.1.4-documentation.zip').read_bytes())
        with ZipFile(self.output / 'zooglass-0.1.4-documentation-handoff.zip') as bundle:
            self.assertEqual(set(bundle.namelist()), set(assets.inventory(self.handoff)))
            for name in bundle.namelist():
                self.assertEqual(bundle.read(name), (self.handoff / name).read_bytes())

    def test_changed_and_extra_output_cannot_resume(self):
        self.prepare()
        (self.output / 'release-notes.md').write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError, 'asset changed'):
            self.prepare()
        (self.output / 'release-notes.md').write_bytes((self.package / 'embedded/evidence/release-notes.md').read_bytes())
        (self.output / 'unexpected').write_bytes(b'extra')
        with self.assertRaisesRegex(ValueError, 'inventory'):
            self.prepare()

    def test_moving_documentation_and_input_overlap_are_refused(self):
        (self.handoff / 'editions/0.1.4/content.zip').write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError, 'bundle changed'):
            self.prepare()
        with self.assertRaisesRegex(ValueError, 'separate'):
            assets.prepare_assets(self.admitted, self.handoff, self.package / 'assets')
        self.assertFalse(self.output.exists())


if __name__ == '__main__':
    unittest.main()

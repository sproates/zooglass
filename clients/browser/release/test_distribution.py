"""Check both downloads against the browser suite's prepared module tree."""
import hashlib
import json
from pathlib import Path
import subprocess
import tarfile
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from prepare import CLIENT, ROOT, TSC, prepare


class BrowserDistribution(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.root = Path(temp.name)
        cls.output = cls.root / 'first'
        prepare('0.0.0', cls.output)
        cls.package = cls.output / 'zooglass-browser-0.0.0.tgz'
        cls.download = cls.output / 'zooglass-browser-0.0.0.zip'

    def test_reproducible_with_checksums(self):
        second = self.root / 'second'
        prepare('0.0.0', second)
        files = [self.package, self.download]
        self.assertEqual(sorted(p.name for p in self.output.iterdir()),
                         ['SHA256SUMS', *(p.name for p in files)])
        sums = []
        for path in files:
            data = path.read_bytes()
            self.assertEqual(data, (second / path.name).read_bytes())
            sums.append(f'{hashlib.sha256(data).hexdigest()}  {path.name}')
        self.assertEqual((self.output / 'SHA256SUMS').read_text().splitlines(), sums)

    def test_archive_contents_match_the_tested_browser_assets(self):
        dist = CLIENT / 'dist'
        modules = {p.relative_to(dist).as_posix() for p in dist.rglob('*.js')}
        self.assertIn('browser/zooglass-browser.js', modules)
        self.assertIn('node/src/lossless.js', modules)
        with ZipFile(self.download) as web, tarfile.open(self.package) as npm:
            self.assertEqual(sorted(web.namelist()),
                             sorted(modules | {'README.md', 'LICENSE', 'index.html'}))
            self.assertEqual(web.read('index.html'), (dist / 'index.html').read_bytes())
            self.assertEqual(web.read('LICENSE'), (ROOT / 'LICENSE').read_bytes())
            for name in modules:
                self.assertEqual(web.read(name), (dist / name).read_bytes())
                self.assertEqual(npm.extractfile('package/dist/' + name).read(), web.read(name))
            for name in ('LICENSE', 'README.md'):
                self.assertEqual(npm.extractfile('package/' + name).read(), web.read(name))
            self.assertNotIn(b'VERSION', web.read('README.md'))

    def test_application_installs_offline_and_uses_public_exports(self):
        app = self.root / 'consumer'
        app.mkdir()
        (app / 'package.json').write_text('{"private":true,"type":"module"}')
        subprocess.run(['npm', 'install', '--offline', '--ignore-scripts', '--no-audit',
                        '--no-fund', '--cache', self.root / 'cache', self.package],
                       cwd=app, check=True)
        installed = app / 'node_modules/@zooglass/browser'
        metadata = json.loads((installed / 'package.json').read_text())
        self.assertEqual(metadata['name'], '@zooglass/browser')
        self.assertEqual(metadata['version'], '0.0.0')
        self.assertFalse(metadata.get('private'))
        self.assertFalse({'dependencies', 'scripts', 'devDependencies'} & metadata.keys())
        (app / 'consumer.ts').write_text("""
import { createViewer, type Viewer } from '@zooglass/browser';
const makeViewer = (): Viewer => createViewer({
  access: 'open', resources: [{viewId: 'orders', entityId: '42'}],
});
const version = (v: Viewer): bigint | undefined =>
  v.getState().resources[0].current?.version;
// @ts-expect-error A protected screen needs a clearing hook.
createViewer({access: 'protected', resources: [], endpoint: 'wss://example.org'});
""")
        subprocess.run(['node', TSC, '--strict', '--target', 'es2023', '--module',
                        'nodenext', '--noEmit', 'consumer.ts'], cwd=app, check=True)
        subprocess.run(['node', '--input-type=module', '--eval', """
import { createViewer, Decimal, toSafeInteger } from '@zooglass/browser';
if (typeof createViewer !== 'function' || toSafeInteger(new Decimal('42')) !== 42) {
  throw new Error('Broken browser exports');
}
"""], cwd=app, check=True)

    def test_failed_pack_leaves_no_partial_download(self):
        output = self.root / 'failed'
        with patch('prepare.pack', side_effect=ValueError('Bad npm archive')):
            with self.assertRaisesRegex(ValueError, 'Bad npm archive'):
                prepare('1.2.3', output)
        self.assertFalse(output.exists())

    def test_invalid_versions_and_existing_output_are_rejected(self):
        for version in ['01.2.3', '1.2', '1.0.0-beta', '../1.2.3', '1.0.0\n']:
            with self.subTest(version=version), self.assertRaises(ValueError):
                prepare(version, self.root / 'invalid')
        self.assertFalse((self.root / 'invalid').exists())
        with self.assertRaises(FileExistsError):
            prepare('0.0.0', self.output)


if __name__ == '__main__':
    unittest.main()

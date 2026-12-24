"""Check both downloads against the browser suite's prepared module tree."""
import hashlib
from pathlib import Path
import tarfile
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from consumer import check_consumer
from prepare import CLIENT, ROOT, prepare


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
        check_consumer(self.root / 'consumer', self.package, '0.0.0')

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

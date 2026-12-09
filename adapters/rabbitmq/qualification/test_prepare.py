import hashlib
import importlib.util
import io
import json
from pathlib import Path
import tempfile
import sys
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('rabbit_probe_prepare', Path(__file__).with_name('prepare.py'))
prepare = importlib.util.module_from_spec(spec)
spec.loader.exec_module(prepare)


class LibraryPreparationTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.seed = Path(self.temporary.name)
        self.artifact = 'example/client/1/client-1.jar'
        self.content = b'pinned library fixture'
        self.digest = hashlib.sha256(self.content).hexdigest()

    def write_seed(self, content):
        path = self.seed / self.artifact
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)

    def test_seed_is_verified_without_network(self):
        self.write_seed(self.content)
        with patch.object(prepare.urllib.request, 'urlopen') as download:
            self.assertEqual(prepare.library_bytes(self.artifact, self.digest, self.seed), self.content)
            download.assert_not_called()

    def test_missing_seed_does_not_fall_back_to_network(self):
        with patch.object(prepare.urllib.request, 'urlopen') as download:
            with self.assertRaises(FileNotFoundError):
                prepare.library_bytes(self.artifact, self.digest, self.seed)
            download.assert_not_called()

    def test_corrupt_seed_is_rejected_without_network(self):
        self.write_seed(b'corrupt')
        with patch.object(prepare.urllib.request, 'urlopen') as download:
            with self.assertRaisesRegex(ValueError, 'digest'):
                prepare.library_bytes(self.artifact, self.digest, self.seed)
            download.assert_not_called()

    def test_explicit_download_keeps_digest_validation(self):
        with patch.object(prepare.urllib.request, 'urlopen', return_value=io.BytesIO(self.content)) as download:
            self.assertEqual(prepare.library_bytes(self.artifact, self.digest, None), self.content)
            download.assert_called_once_with('https://repo.maven.apache.org/maven2/' + self.artifact, timeout=30)
        with patch.object(prepare.urllib.request, 'urlopen', return_value=io.BytesIO(b'corrupt')):
            with self.assertRaisesRegex(ValueError, 'digest'):
                prepare.library_bytes(self.artifact, self.digest, None)

    def test_seed_command_records_verified_bytes_without_downloading(self):
        self.write_seed(self.content)
        output = self.seed / 'prepared'
        with patch.object(sys, 'argv', ['prepare.py', str(output), '--seed', str(self.seed)]), \
                patch.object(prepare, 'LIBRARIES', {self.artifact: self.digest}), \
                patch.object(prepare.urllib.request, 'urlopen') as download, \
                patch.object(prepare.subprocess, 'run') as compile_probe:
            prepare.main()
        download.assert_not_called()
        compile_probe.assert_called_once()
        self.assertEqual((output / 'lib/client-1.jar').read_bytes(), self.content)
        self.assertEqual(json.loads((output / 'manifest.json').read_text())['lib/client-1.jar'], self.digest)

    def test_size_bound_applies_to_both_sources_even_with_matching_hash(self):
        content = b'x' * (4 * 1024 * 1024 + 1)
        digest = hashlib.sha256(content).hexdigest()
        self.write_seed(content)
        with self.assertRaisesRegex(ValueError, 'size'):
            prepare.library_bytes(self.artifact, digest, self.seed)
        with patch.object(prepare.urllib.request, 'urlopen', return_value=io.BytesIO(content)):
            with self.assertRaisesRegex(ValueError, 'size'):
                prepare.library_bytes(self.artifact, digest, None)


if __name__ == '__main__':
    unittest.main()

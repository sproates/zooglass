"""Offline archive and notice contracts; no builds, downloads or signing."""
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import tempfile
import subprocess
import unittest
from unittest.mock import patch
from zipfile import ZipFile, ZipInfo

import distribution
import notices


def zip_bytes(entries):
    out = BytesIO()
    with ZipFile(out, 'w') as archive:
        for name, data in entries.items():
            archive.writestr(name, data)
    return out.getvalue()


class NoticeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        (self.root / 'loader.txt').write_bytes(b'original loader licence\r\n')
        self.classes = {'org/springframework/boot/loader/Launcher.class': sha256(b'loader').hexdigest()}
        loader = {'version': 'fixture', 'classesSha256': sha256(json.dumps(self.classes,sort_keys=True,separators=(',', ':')).encode()).hexdigest(),
                  'files': {'loader.txt': sha256((self.root / 'loader.txt').read_bytes()).hexdigest()}}
        self.supplements = {'format': 1, 'loader': loader, 'dependencies': {}}
        self.enterContext(patch.object(notices, 'SUPPLEMENTS', self.root))

    def scan(self, dependencies):
        (self.root / 'supplements.json').write_text(json.dumps(self.supplements))
        path = self.root / 'service.jar'
        path.write_bytes(zip_bytes({'org/springframework/boot/loader/Launcher.class': b'loader',
                                    **{'BOOT-INF/lib/' + name: data for name, data in dependencies.items()}}))
        return notices.inventory(path)

    def test_suffix_nested_and_mixed_case_notices_are_preserved_exactly(self):
        texts = {'META-INF/Parser-ThirdParty-LICENSE': b'parser\r\n',
                 'META-INF/licenses/subcomponent/META-INF/LICENSE': b'nested',
                 'META-INF/notice.txt': b'notice'}
        entries, report = self.scan({'dependency.jar': zip_bytes(texts)})
        for name, data in texts.items():
            self.assertEqual(entries['third-party/dependency.jar/' + name], data)
        self.assertEqual(report['unresolved'], [])
        self.assertEqual(len(report['components']), 2)

    def test_missing_text_is_explicit_and_unreviewed_loader_fails(self):
        _, report = self.scan({'missing.jar': zip_bytes({'Some.class': b'code'})})
        self.assertEqual(report['unresolved'], ['missing.jar'])
        self.supplements['loader']['classesSha256'] = '0' * 64
        with self.assertRaisesRegex(ValueError, 'Loader differs'):
            self.scan({'missing.jar': zip_bytes({})})

    def test_supplement_is_bound_to_dependency_and_original_text(self):
        data = zip_bytes({'Some.class': b'code'})
        self.supplements['dependencies']['missing.jar'] = {'artifactSha256': sha256(data).hexdigest(),
            'files': {'loader.txt': sha256((self.root / 'loader.txt').read_bytes()).hexdigest()}}
        _, report = self.scan({'missing.jar': data})
        self.assertEqual(report['unresolved'], [])
        with self.assertRaisesRegex(ValueError, 'Dependency differs'):
            self.scan({'missing.jar': zip_bytes({'Some.class': b'changed'})})
        (self.root / 'loader.txt').write_bytes(b'changed text')
        with self.assertRaisesRegex(ValueError, 'Changed notice'):
            self.scan({'missing.jar': data})

    def test_unsafe_case_collision_and_symlink_archives_rejected(self):
        for entries in ({'../LICENSE': b'x'}, {'META-INF/NOTICE': b'x', 'META-INF/notice': b'y'},
                        {'C:/LICENSE': b'x'}, {'a\\LICENSE': b'x'},
                        {'a//LICENSE': b'x'}, {'a': b'file', 'a/LICENSE': b'text'},
                        {'a/': b'', 'a': b'file'}):
            with self.subTest(entries=entries), ZipFile(BytesIO(zip_bytes(entries))) as archive:
                with self.assertRaises(ValueError):
                    notices.checked_entries(archive)
        out = BytesIO()
        with ZipFile(out, 'w') as archive:
            info = ZipInfo('LICENSE'); info.create_system = 3; info.external_attr = 0o120777 << 16
            archive.writestr(info, b'/somewhere')
        with ZipFile(BytesIO(out.getvalue())) as archive, self.assertRaises(ValueError):
            notices.checked_entries(archive)


class DistributionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.combined = self.root / 'combined'; self.combined.mkdir()
        (self.combined / 'zooglass-0.1.4.jar').write_bytes(b'prepared fixture bytes')
        (self.combined / 'manifest.json').write_text('{}')
        self.record = {'version': '0.1.4', 'source': {'commit': 'a' * 40},
                       'service': {'file': 'zooglass-0.1.4.jar'}}
        self.enterContext(patch.object(distribution, 'verify_candidate', return_value=self.record))
        self.notices = self.enterContext(patch.object(distribution, 'inventory', return_value=({}, {'unresolved': []})))
        self.first, self.second = self.root / 'first', self.root / 'second'

    def assemble(self, name):
        path = self.root / name
        distribution.assemble(path, self.combined, self.first, self.second)
        return path

    def test_example_cli_runs_through_a_symlink_instead_of_silently_exiting(self):
        alias = self.root / 'run-example.mjs'
        alias.symlink_to(distribution.EXAMPLES / 'run-example.mjs')
        result = subprocess.run(['node', str(alias), 'invalid-example'],
                                capture_output=True, text=True, timeout=10)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('Choose orders, sales or sales-restart', result.stderr)

    def test_reproducible_archive_has_real_examples_and_acyclic_checksums(self):
        first, second = self.assemble('one'), self.assemble('two')
        for path in first.iterdir():
            self.assertEqual(path.read_bytes(), (second / path.name).read_bytes())
        sums = (first / 'SHA256SUMS').read_text().splitlines()
        self.assertEqual(len(sums), 3)
        for line in sums:
            digest, name = line.split('  ')
            self.assertNotEqual(name, 'SHA256SUMS')
            self.assertEqual(digest, sha256((first / name).read_bytes()).hexdigest())
        with ZipFile(first / 'zooglass-0.1.4-service.zip') as archive:
            self.assertEqual(archive.read('zooglass-0.1.4/examples/run-example.mjs'),
                             (distribution.EXAMPLES / 'run-example.mjs').read_bytes())
            self.assertIn(b'ZooGlass 0.1.4', archive.read('zooglass-0.1.4/README.md'))
            self.assertEqual({e.date_time for e in archive.infolist()}, {(1980, 1, 1, 0, 0, 0)})
        distribution.verify(first, self.combined, self.first, self.second)

    def test_changed_archive_or_inventory_fails_even_with_rehashed_checksum(self):
        output = self.assemble('one')
        archive = output / 'zooglass-0.1.4-service.zip'; archive.write_bytes(b'changed')
        (output / 'SHA256SUMS').write_text(sha256(b'changed').hexdigest() + '  ' + archive.name + '\n')
        with self.assertRaisesRegex(ValueError, 'differs'):
            distribution.verify(output, self.combined, self.first, self.second)
        (output / 'extra').write_text('extra')
        with self.assertRaisesRegex(ValueError, 'inventory'):
            distribution.verify(output, self.combined, self.first, self.second)

    def test_missing_notices_and_existing_destination_fail_before_publication(self):
        self.notices.return_value = ({}, {'unresolved': ['unknown.jar']})
        with self.assertRaisesRegex(ValueError, 'Missing upstream notice'):
            self.assemble('one')
        self.assertFalse((self.root / 'one').exists())
        with self.assertRaisesRegex(ValueError, 'already exists'):
            distribution.assemble(self.combined, self.combined, self.first, self.second)


if __name__ == '__main__':
    unittest.main()

"""Consume explicitly prepared signatures; tests never generate keys or build artifacts."""
from hashlib import sha256, new as hash_new
import json
import os
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from archives import write_archive
from compatibility_manifest import digest, inventory, write_json
from release_bundle import CHECKSUMS, fingerprint, valid_signature, verify_bundle


class SignaturePolicyTests(unittest.TestCase):
    primary = 'A' * 40

    def status(self, signer=None, primary=None):
        return '[GNUPG:] VALIDSIG ' + (signer or self.primary) + ' 2026-12-07 1 0 4 0 22 8 00 ' + (primary or self.primary)

    def test_primary_and_bound_subkey(self):
        valid_signature(self.status(), self.primary)
        valid_signature(self.status('B' * 40), self.primary)

    def test_wrong_key_multiple_signatures_and_failure_statuses(self):
        for status in [self.status(primary='B' * 40), self.status() + '\n' + self.status(), '',
                       self.status() + '\n[GNUPG:] REVKEYSIG bad', '[GNUPG:] GOODSIG short identity']:
            with self.subTest(status=status), self.assertRaises(ValueError):
                valid_signature(status, self.primary)

    def test_full_primary_fingerprint_required(self):
        for value in ['abcd', 'a' * 40, 'A' * 41, ' A' * 40]:
            with self.assertRaises(ValueError):
                fingerprint(value)


class SigningFixtureCleanupTests(unittest.TestCase):
    def test_agent_is_killed_before_home_removal_when_generation_fails(self):
        from prepare_signing_fixture import prepare
        calls = []
        def run(command, **options):
            calls.append(command)
            self.assertTrue(Path(command[2]).is_dir())
            if command[0] == 'gpg':
                raise RuntimeError('generation failed')
            self.assertEqual(command[-2:], ['--kill', 'gpg-agent'])
            self.assertEqual(options['timeout'], 15)
        with tempfile.TemporaryDirectory() as temporary, patch('prepare_signing_fixture.subprocess.run', side_effect=run):
            with self.assertRaisesRegex(RuntimeError, 'generation failed'):
                prepare(Path(temporary) / 'fixture')
        self.assertEqual([command[0] for command in calls], ['gpg', 'gpgconf'])
        self.assertEqual(calls[0][2], calls[1][2])
        self.assertFalse(Path(calls[0][2]).exists())


class PreparedSignatureTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        path = os.environ.get('ZOOGLASS_SIGNING_FIXTURE')
        if not path:
            raise unittest.SkipTest('Explicit prepare_signing_fixture.py output required for genuine signature checks')
        cls.fixture = Path(path)
        cls.primary = json.loads((cls.fixture / 'fixture.json').read_text())['primaryFingerprint']

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.directory = Path(self.temporary.name) / 'bundle'
        evidence = self.directory / 'evidence'
        evidence.mkdir(parents=True)
        self.prefix = 'io/zooglass/zooglass-embedded/0.1.0/'
        self.entries = {}
        payload = {}
        for path in sorted(self.fixture.iterdir()):
            if path.suffix not in ['.jar', '.pom']:
                continue
            data = path.read_bytes()
            payload[path.name] = sha256(data).hexdigest()
            self.entries[self.prefix + path.name] = data
            self.entries[self.prefix + path.name + '.asc'] = Path(str(path) + '.asc').read_bytes()
            for algorithm in CHECKSUMS:
                self.entries[self.prefix + path.name + '.' + algorithm] = (hash_new(algorithm, data).hexdigest() + '\n').encode()
        candidate = {'coordinates': {'groupId': 'io.zooglass', 'artifactId': 'zooglass-embedded', 'version': '0.1.0'},
                     'source': {'commit': '1' * 40}, 'payload': payload, 'dependencies': {}}
        write_json(evidence / 'candidate.json', candidate)
        candidate_pin = digest(evidence / 'candidate.json')
        write_json(evidence / 'compatibility.json', {'status': 'passed', 'candidateManifestSha256': candidate_pin})
        write_json(evidence / 'reproducibility.json', {'source': '1' * 40, 'payload': payload})
        (evidence / 'release-notes.md').write_text('Synthetic test evidence, not release qualification.\n')
        shutil.copyfile(self.fixture / 'public-key.asc', evidence / 'public-key.asc')
        self.manifest = {'format': 1, **candidate, 'candidateManifestSha256': candidate_pin,
                         'primaryFingerprint': self.primary}
        self.reseal()

    def reseal(self):
        write_archive(self.directory / 'bundle.zip', self.entries)
        self.manifest['bundleSha256'] = digest(self.directory / 'bundle.zip')
        self.manifest['files'] = inventory(self.directory, {'manifest.json'})
        write_json(self.directory / 'manifest.json', self.manifest)
        self.pin = digest(self.directory / 'manifest.json')

    def verify(self, pin=None, primary=None):
        return verify_bundle(self.directory, pin or self.pin, self.fixture / 'public-key.asc', primary or self.primary)

    def test_real_prepared_signatures_verify_without_build_or_network(self):
        import subprocess
        original = subprocess.run
        def guarded(command, *args, **kwargs):
            self.assertEqual(command[0], 'gpg')
            self.assertIn('--no-auto-key-retrieve', command)
            self.assertIn('--no-auto-key-import', command)
            self.assertNotIn('--detach-sign', command)
            return original(command, *args, **kwargs)
        with patch('subprocess.run', side_effect=guarded):
            self.assertEqual(self.verify()['bundleSha256'], self.manifest['bundleSha256'])

    def test_manifest_resealing_requires_external_approval(self):
        original_pin = self.pin
        (self.directory / 'evidence/release-notes.md').write_text('Changed')
        self.reseal()
        with self.assertRaisesRegex(ValueError, 'independent pin'):
            self.verify(original_pin)

    def test_changed_payload_fails_even_with_resealed_hashes(self):
        name = next(name for name in self.entries if name.endswith('.pom'))
        data = b'changed bytes'
        self.entries[name] = data
        self.manifest['payload'][name.rsplit('/', 1)[1]] = sha256(data).hexdigest()
        for algorithm in CHECKSUMS:
            self.entries[name + '.' + algorithm] = (hash_new(algorithm, data).hexdigest() + '\n').encode()
        candidate = self.directory / 'evidence/candidate.json'
        value = json.loads(candidate.read_text())
        value['payload'] = self.manifest['payload']
        write_json(candidate, value)
        self.manifest['candidateManifestSha256'] = digest(candidate)
        write_json(self.directory / 'evidence/compatibility.json', {'status': 'passed', 'candidateManifestSha256': digest(candidate)})
        write_json(self.directory / 'evidence/reproducibility.json', {'source': '1' * 40, 'payload': value['payload']})
        self.reseal()
        with self.assertRaisesRegex(ValueError, 'GPG'):
            self.verify()

    def test_extra_and_missing_zip_entries_rejected(self):
        for name in [self.prefix + 'extra.jar']:
            self.entries[name] = b'x'
            self.reseal()
            with self.assertRaisesRegex(ValueError, 'ZIP inventory'):
                self.verify()
            del self.entries[name]
        self.entries.pop(next(name for name in self.entries if name.endswith('.asc')))
        self.reseal()
        with self.assertRaisesRegex(ValueError, 'ZIP inventory'):
            self.verify()

    def test_duplicate_and_traversal_zip_entries_rejected(self):
        for name in ['../escape', next(iter(self.entries))]:
            self.reseal()
            import warnings
            with warnings.catch_warnings():
                warnings.simplefilter('ignore', UserWarning)
                with ZipFile(self.directory / 'bundle.zip', 'a') as archive:
                    archive.writestr(name, b'unsafe')
            self.manifest['bundleSha256'] = digest(self.directory / 'bundle.zip')
            self.manifest['files'] = inventory(self.directory, {'manifest.json'})
            write_json(self.directory / 'manifest.json', self.manifest)
            self.pin = digest(self.directory / 'manifest.json')
            with self.assertRaisesRegex(ValueError, 'ZIP inventory'):
                self.verify()

    def test_bad_checksum_and_unapproved_key_rejected(self):
        name = next(name for name in self.entries if name.endswith('.sha1'))
        self.entries[name] = b'0' * 40 + b'\n'
        self.reseal()
        with self.assertRaisesRegex(ValueError, 'checksum'):
            self.verify()
        with self.assertRaisesRegex(ValueError, 'manifest'):
            self.verify(primary='B' * 40)

    def test_unexpected_private_material_or_unbound_report_rejected(self):
        (self.directory / 'private-key.asc').write_text('secret')
        self.reseal()
        with self.assertRaisesRegex(ValueError, 'inventory'):
            self.verify()
        (self.directory / 'private-key.asc').unlink()
        write_json(self.directory / 'evidence/compatibility.json', {'status': 'failed'})
        self.reseal()
        with self.assertRaisesRegex(ValueError, 'Compatibility'):
            self.verify()


if __name__ == '__main__':
    unittest.main()

"""Consume an explicitly prepared signed package; no key generation, builds or downloads."""
from contextlib import contextmanager
from copy import deepcopy
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import signed_package
from compatibility_manifest import digest, inventory, write_json
from prepare_package_rehearsal import prepare


class PreparationTests(unittest.TestCase):
    def test_failed_qualification_blocks_signing_and_output_creation(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            output = root / 'output'
            with patch.object(signed_package, 'verify_report', side_effect=ValueError('invalid qualification')), \
                    patch.object(signed_package, 'sign') as signer:
                with self.assertRaisesRegex(ValueError, 'invalid qualification'):
                    signed_package.freeze_package(root / 'candidate', root / 'prepared', 'a' * 64,
                        root / 'qualification', 'b' * 64, root / 'embedded', 'c' * 64,
                        output, root / 'key', 'A' * 40)
                signer.assert_not_called()
                self.assertFalse(output.exists())

    def test_existing_or_overlapping_output_is_refused_before_signing(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            for output in (root, root / 'candidate/package', root / 'key/package'):
                with self.subTest(output=output), patch.object(signed_package, 'verify_report') as report, \
                        patch.object(signed_package, 'sign') as signer, self.assertRaises(ValueError):
                    signed_package.freeze_package(root / 'candidate', root / 'prepared', 'a' * 64,
                        root / 'qualification', 'b' * 64, root / 'embedded', 'c' * 64,
                        output, root / 'key', 'A' * 40)
                signer.assert_not_called()
                report.assert_not_called()

    def test_failed_key_generation_still_reaps_disposable_agent(self):
        calls = []
        def run(command, **options):
            calls.append(command)
            self.assertTrue(Path(command[2]).is_dir())
            if command[0] == 'gpg':
                raise RuntimeError('generation failed')
            self.assertEqual(command[-2:], ['--kill', 'gpg-agent'])
        with tempfile.TemporaryDirectory() as temporary, patch.dict(os.environ, {}, clear=True), \
                patch('prepare_package_rehearsal.subprocess.run', side_effect=run):
            root = Path(temporary)
            with self.assertRaisesRegex(RuntimeError, 'generation failed'):
                prepare(root / 'candidate', root / 'prepared', 'a' * 64, root / 'qualification',
                        'b' * 64, root / 'notes', root / 'output')
            self.assertFalse((root / 'output/reference.json').exists())
        self.assertEqual([command[0] for command in calls], ['gpg', 'gpgconf'])
        self.assertFalse(Path(calls[0][2]).exists())

    def test_rehearsal_refuses_publisher_credentials_before_any_process(self):
        with patch.dict(os.environ, {'ZOOGLASS_CENTRAL_TOKEN': 'fixture-not-a-token'}), \
                patch('prepare_package_rehearsal.subprocess.run') as run:
            with self.assertRaisesRegex(ValueError, 'Unset publisher credentials'):
                prepare('a', 'b', '0' * 64, 'c', '1' * 64, 'd', 'e')
            run.assert_not_called()


class PreparedPackageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        value = os.environ.get('ZOOGLASS_PACKAGE_REHEARSAL')
        if not value:
            raise unittest.SkipTest('Explicit prepare_package_rehearsal.py output required')
        cls.fixture = Path(value).resolve()
        cls.reference = json.loads((cls.fixture / 'reference.json').read_text())
        if cls.reference['purpose'] != 'local-rehearsal-only':
            raise ValueError('Expected a disposable rehearsal fixture')

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.package = Path(self.temp.name) / 'package'
        shutil.copytree(self.fixture / 'package', self.package)
        self.pin = self.reference['packageManifestSha256']
        self.primary = self.reference['primaryFingerprint']
        self.key = self.package / 'embedded/evidence/public-key.asc'

    def verify(self, pin=None):
        return signed_package.verify_package(self.package, pin or self.pin, self.key, self.primary)

    def reseal_hashes(self):
        value = json.loads((self.package / 'manifest.json').read_text())
        value['files'] = inventory(self.package, {'manifest.json', 'manifest.json.asc'})
        write_json(self.package / 'manifest.json', value)
        return digest(self.package / 'manifest.json')

    def test_real_signatures_verify_offline_after_original_inputs_are_gone(self):
        original = subprocess.run
        def offline(command, *args, **kwargs):
            self.assertEqual(command[0], 'gpg')
            self.assertIn('--no-auto-key-retrieve', command)
            self.assertIn('--no-auto-key-import', command)
            self.assertNotIn('--detach-sign', command)
            return original(command, *args, **kwargs)
        with patch('subprocess.run', side_effect=offline):
            value = self.verify()
        self.assertIs(value['releaseReady'], False)
        self.assertIn('versioned-documentation', value['pending'])
        self.assertEqual(value['tag'], 'v' + value['version'])

    def test_wrong_pin_and_wrong_signer_are_rejected(self):
        with self.assertRaisesRegex(ValueError, 'retained pin'):
            self.verify('0' * 64)
        with self.assertRaisesRegex(ValueError, 'identity'):
            signed_package.verify_package(self.package, self.pin, self.key, 'A' * 40)

    def test_changed_files_extra_files_and_symlinks_are_rejected(self):
        original = (self.package / 'qualification/report.json').read_bytes()
        (self.package / 'qualification/report.json').write_bytes(original + b' ')
        with self.assertRaisesRegex(ValueError, 'inventory'):
            self.verify()
        (self.package / 'qualification/report.json').write_bytes(original)
        extra = self.package / 'private-key.asc'; extra.write_text('unexpected')
        with self.assertRaisesRegex(ValueError, 'inventory'):
            self.verify()
        extra.unlink(); extra.symlink_to(self.key)
        with self.assertRaisesRegex(ValueError, 'symlinks'):
            self.verify()

    def test_resealing_hashes_cannot_replace_the_real_outer_signature(self):
        (self.package / 'embedded/evidence/release-notes.md').write_text('changed')
        with self.assertRaisesRegex(ValueError, 'GPG'):
            self.verify(self.reseal_hashes())

    def test_service_checksum_signature_is_verified_independently(self):
        (self.package / 'service/SHA256SUMS.asc').write_bytes((self.package / 'manifest.json.asc').read_bytes())
        # Isolate the second signature check: outer verification is separately exercised above.
        pin = self.reseal_hashes()
        from package_signatures import verifier as real_verifier
        @contextmanager
        def skip_outer(key, primary):
            with real_verifier(key, primary) as verify:
                yield lambda path: verify(path) if path.name == 'SHA256SUMS' else None
        with patch.object(signed_package, 'verifier', skip_outer), self.assertRaisesRegex(ValueError, 'GPG'):
            self.verify(pin)

    def test_semantics_reject_inconsistent_evidence_even_after_hash_resealing(self):
        # Crypto authenticity is tested above. This case isolates semantic checks
        # against an authorised producer accidentally signing contradictory evidence.
        @contextmanager
        def signature_fixture(*args):
            yield lambda path: None
        report_path = self.package / 'qualification/report.json'
        original = json.loads(report_path.read_text())
        for field, changed in [('status', 'failed'), ('node', 'v25.0.0'), ('releaseReady', True),
                               ('embedded', {**original['embedded'], 'apiPolicy': 'unclassified'})]:
            report = deepcopy(original); report[field] = changed
            write_json(report_path, report)
            value = json.loads((self.package / 'manifest.json').read_text())
            value['localQualificationSha256'] = digest(report_path)
            write_json(self.package / 'manifest.json', value)
            with self.subTest(field=field), patch.object(signed_package, 'verifier', signature_fixture), \
                    self.assertRaises(ValueError):
                self.verify(self.reseal_hashes())

    def test_service_and_library_cannot_be_mixed_across_source_or_version(self):
        @contextmanager
        def signature_fixture(*args):
            yield lambda path: None
        candidate_path = self.package / 'combined-candidate.json'
        original = json.loads(candidate_path.read_text())
        series, patch_number = original['version'].rsplit('.', 1)
        other_version = f'{series}.{int(patch_number) + 1}'
        for change in ({**original, 'source': {**original['source'], 'commit': 'f' * 40}},
                       {**original, 'version': other_version},
                       {**original, 'embeddedManifestSha256': '0' * 64}):
            write_json(candidate_path, change)
            with self.subTest(change=change['version']), patch.object(signed_package, 'verifier', signature_fixture), \
                    self.assertRaisesRegex(ValueError, 'different identities'):
                self.verify(self.reseal_hashes())


if __name__ == '__main__':
    unittest.main()

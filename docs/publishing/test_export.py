"""Offline export contracts: pinned source, unchanged API bytes and closed bundles."""
import copy
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

import export as exporter


class ExportTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.repo = self.root / 'repo'; self.repo.mkdir()
        def git(*args):
            return subprocess.check_output(['git', '-C', str(self.repo), *args], stderr=subprocess.DEVNULL).decode().strip()
        self.git = git
        git('init', '-q')
        git('config', 'user.name', 'sproates')
        git('config', 'user.email', '218187+sproates@users.noreply.github.com')
        (self.repo / 'guide.md').write_text('# Original guide\n')
        (self.repo / 'sample.json').write_text('{"value":1}\n')
        (self.repo / 'linked.md').symlink_to('guide.md')
        git('add', '.'); git('commit', '-qm', 'Fixture source')
        self.commit = git('rev-parse', 'HEAD')
        self.prepared = self.root / 'prepared'; self.prepared.mkdir()
        self.api = b'original published API bytes'
        (self.prepared / 'zooglass-embedded-0.1.3-javadoc.jar').write_bytes(self.api)
        self.record = {'version': '0.1.3', 'profiles': ['embedded'], 'sourceCommit': self.commit,
                       'status': 'published', 'tag': 'embedded-v0.1.3', 'publishedAt': '2026-12-09T19:01:59Z',
                       'coordinates': {'groupId': 'io.zooglass', 'artifactId': 'zooglass-embedded', 'version': '0.1.3'},
                       'evidence': {}, 'documentation': {'status': 'unprepared'},
                       'artifacts': {'zooglass-embedded-0.1.3-javadoc.jar': {'sha256': exporter.digest(self.api)}}}
        self.plan = {'format': 1, 'version': '0.1.3', 'guideSourceCommit': self.commit,
                     'documentationRevision': 1, 'retrospective': False, 'status': 'preview',
                     'topics': [{'id': 'start', 'profile': 'embedded', 'title': 'Start', 'source': 'guide.md'}],
                     'assets': ['sample.json']}
        self.verifier = patch.object(exporter.prepare, 'verify').start()
        self.addCleanup(patch.stopall)

    def bundle(self, name='output'):
        output = self.root / name
        pin = exporter.export(self.record, self.plan, self.prepared, output, self.repo)
        return output / 'content.zip', pin

    def test_export_uses_committed_source_and_preserves_original_api(self):
        (self.repo / 'guide.md').write_text('uncommitted change')
        path, pin = self.bundle()
        with ZipFile(path) as archive:
            self.assertEqual(archive.read('content/guide.md'), b'# Original guide\n')
            self.assertEqual(archive.read('api/javadoc.jar'), self.api)
            self.assertNotIn('content/linked.md', archive.namelist())
        self.assertEqual(exporter.verify_bundle(path, pin, self.record)['plan'], self.plan)
        self.assertEqual(self.verifier.call_count, 2)
        _, second = self.bundle('second')
        self.assertEqual(pin, second)
        with self.assertRaises(FileExistsError): self.bundle()

    def test_unknown_profiles_topics_and_provenance_are_rejected(self):
        changes = [lambda p: p.update(status='complete'),
                   lambda p: p.update(guideSourceCommit='main'),
                   lambda p: p.update(guideSourceCommit='a' * 40),
                   lambda p: p['topics'][0].update(profile='service'),
                   lambda p: p['topics'].append(copy.deepcopy(p['topics'][0])),
                   lambda p: p['assets'].append('sample.json'),
                   lambda p: p.update(unexpected=True)]
        for change in changes:
            plan = copy.deepcopy(self.plan); change(plan)
            with self.subTest(plan=plan), self.assertRaises(ValueError): exporter.check_plan(plan, self.record)
        plan = dict(self.plan, retrospective=True, guideSourceCommit='a' * 40)
        exporter.check_plan(plan, self.record)

    def test_missing_symlink_and_unsafe_source_are_rejected(self):
        for source in ['missing.md', 'linked.md', '../secret.md', '/outside.md', 'a/../guide.md']:
            self.plan['topics'][0]['source'] = source
            with self.subTest(source=source), self.assertRaises(ValueError): self.bundle()
        self.assertFalse((self.root / 'output').exists())

    def test_changed_api_or_failed_preparation_verification_blocks_export(self):
        (self.prepared / 'zooglass-embedded-0.1.3-javadoc.jar').write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError, 'Javadoc changed'): self.bundle()
        self.verifier.side_effect = ValueError('stale preparation')
        with self.assertRaisesRegex(ValueError, 'stale preparation'): self.bundle()

    def test_tampered_bundle_and_extra_content_are_rejected_even_with_new_outer_pin(self):
        original, pin = self.bundle()
        with self.assertRaisesRegex(ValueError, 'retained pin'):
            exporter.verify_bundle(original, '0' * 64, self.record)
        with ZipFile(original) as archive:
            initial = {name: archive.read(name) for name in archive.namelist()}
        for index, change in enumerate([
            lambda f: f.update({'content/guide.md': b'tampered'}),
            lambda f: f.update({'unexpected.txt': b'extra'}),
            lambda f: f.pop('content/sample.json'),
            lambda f: f.update({'../outside': b'unsafe'}),
        ]):
            files = dict(initial); change(files)
            path = self.root / f'changed-{index}.zip'; exporter.write_zip(path, files)
            with self.subTest(index=index), self.assertRaises(ValueError):
                exporter.verify_bundle(path, exporter.digest(path.read_bytes()), self.record)

    def test_output_cannot_overlap_prepared_inputs(self):
        with self.assertRaisesRegex(ValueError, 'separate'):
            exporter.export(self.record, self.plan, self.prepared, self.prepared / 'nested', self.repo)
        self.assertFalse((self.prepared / 'nested').exists())

    def test_duplicate_manifest_keys_are_rejected(self):
        path, _ = self.bundle()
        with ZipFile(path) as archive:
            files = {name: archive.read(name) for name in archive.namelist()}
        files['manifest.json'] = files['manifest.json'].replace(b'"format": 1,', b'"format": 1, "format": 1,', 1)
        changed = self.root / 'duplicate.zip'; exporter.write_zip(changed, files)
        with self.assertRaises(ValueError):
            exporter.verify_bundle(changed, exporter.digest(changed.read_bytes()), self.record)

    def test_documentation_completion_is_outside_immutable_content_identity(self):
        path, pin = self.bundle()
        completed = copy.deepcopy(self.record)
        completed['documentation'] = {'status': 'complete', 'revision': 2, 'bundleSha256': pin}
        self.assertEqual(exporter.verify_bundle(path, pin, completed)['plan'], self.plan)
        for field, value in [('sourceCommit', 'a' * 40), ('profiles', ['service', 'embedded']),
                             ('artifacts', {'zooglass-embedded-0.1.3-javadoc.jar': {'sha256': 'b' * 64}})]:
            changed = dict(completed, **{field: value})
            with self.subTest(field=field), self.assertRaises(ValueError):
                exporter.verify_bundle(path, pin, changed)

    def test_rewritten_manifest_cannot_substitute_another_edition(self):
        path, _ = self.bundle()
        with ZipFile(path) as archive:
            files = {name: archive.read(name) for name in archive.namelist()}
        manifest = json.loads(files['manifest.json']); manifest['release']['sourceCommit'] = 'b' * 40
        files['manifest.json'] = json.dumps(manifest).encode()
        changed = self.root / 'other.zip'; exporter.write_zip(changed, files)
        with self.assertRaisesRegex(ValueError, 'provenance'):
            exporter.verify_bundle(changed, exporter.digest(changed.read_bytes()), self.record)


if __name__ == '__main__':
    unittest.main()

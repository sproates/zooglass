"""Offline handoff recovery and identity tests; no network or runtime builds."""
import copy
import json
from pathlib import Path
import shutil
import unittest
from unittest.mock import patch
from zipfile import ZipFile, BadZipFile

import catalogue
import export as exporter
import handoff
import test_export


class HandoffTests(unittest.TestCase):
    setUp = test_export.ExportTests.setUp

    def setup_request(self, versions=('0.1.2', '0.1.3')):
        records = catalogue.load(Path(__file__).with_name('catalogue.json'))
        items = []
        for version in versions:
            record = catalogue.edition(records, version)
            record['sourceCommit'] = self.commit
            record['artifacts'][f'zooglass-embedded-{version}-javadoc.jar']['sha256'] = exporter.digest(self.api)
            prepared = self.root / ('prepared-' + version); prepared.mkdir()
            (prepared / f'zooglass-embedded-{version}-javadoc.jar').write_bytes(self.api)
            plan = dict(self.plan, version=version)
            path = self.root / (version + '.json'); path.write_bytes(handoff.encoded(plan))
            items.append({'plan': {'path': path.name, 'sha256': exporter.digest(path.read_bytes())},
                          'prepared': prepared.name, 'sourceReferences': ['sample.json']})
        cat = self.root / 'catalogue.json'; cat.write_bytes(handoff.encoded(records))
        self.value = {'format': 1, 'catalogue': {'path': cat.name, 'sha256': exporter.digest(cat.read_bytes())},
                      'editions': items}
        self.request = self.root / 'request.json'; self.save()
        self.output = self.root / 'handoff'

    def save(self):
        self.request.write_bytes(handoff.encoded(self.value))

    def produce(self):
        return handoff.produce(self.request, self.output, self.repo)

    def test_closed_handoff_and_completed_resume_without_reexport(self):
        self.setup_request()
        pin = self.produce()
        manifest = json.loads((self.output / 'handoff.json').read_text())
        self.assertEqual(pin, exporter.digest((self.output / 'handoff.json').read_bytes()))
        self.assertEqual(manifest['purpose'], 'documentation-preview')
        self.assertEqual([e['version'] for e in manifest['editions']], ['0.1.2', '0.1.3'])
        self.assertNotIn(str(self.root), (self.output / 'handoff.json').read_text())
        with patch.object(exporter, 'export', side_effect=AssertionError('must reuse completed result')):
            self.assertEqual(self.produce(), pin)
        self.assertEqual({p.name for p in self.output.iterdir()}, {'editions', 'handoff.json'})

    def test_resume_after_second_export_failure_reuses_first_edition(self):
        self.setup_request()
        original = exporter.export
        calls = []
        def interrupted(record, *args):
            calls.append(record['version'])
            if record['version'] == '0.1.3':
                raise RuntimeError('interrupted second edition')
            return original(record, *args)
        with patch.object(exporter, 'export', side_effect=interrupted), self.assertRaises(RuntimeError):
            self.produce()
        self.assertFalse(self.output.exists())
        with patch.object(exporter, 'export', wraps=original) as resumed:
            self.produce()
            self.assertEqual([c.args[0]['version'] for c in resumed.call_args_list], ['0.1.3'])

    def test_partial_export_work_is_bounded_and_can_be_retried(self):
        self.setup_request(('0.1.3',))
        def interrupted(record, plan, prepared, output, repository):
            output.mkdir(); (output / 'content.zip').write_bytes(b'incomplete')
            raise RuntimeError('interrupted archive')
        with patch.object(exporter, 'export', side_effect=interrupted), self.assertRaises(RuntimeError):
            self.produce()
        self.produce()
        self.assertFalse((self.root / '.handoff.pending.work').exists())

    def test_changed_request_and_preparation_are_revalidated(self):
        self.setup_request(); self.produce()
        self.value['editions'][0]['sourceReferences'] = ['guide.md']; self.save()
        with self.assertRaisesRegex(ValueError, 'identity'): self.produce()
        self.value['editions'][0]['sourceReferences'] = ['sample.json']; self.save()
        self.verifier.side_effect = ValueError('stale preparation')
        with self.assertRaisesRegex(ValueError, 'stale preparation'): self.produce()

    def test_locations_and_input_order_do_not_change_identity(self):
        self.setup_request(); first = self.produce()
        self.value['editions'].reverse()
        for item in self.value['editions']:
            original = self.root / item['plan']['path']
            moved = original.with_name('moved-' + original.name)
            original.rename(moved); item['plan']['path'] = moved.name
        self.save()
        self.assertEqual(self.produce(), first)

    def test_changed_bundle_sidecar_extra_and_symlink_are_rejected(self):
        for mutation in ['bundle', 'sidecar', 'extra', 'symlink']:
            with self.subTest(mutation=mutation):
                if hasattr(self, 'output') and self.output.exists(): shutil.rmtree(self.output)
                if not hasattr(self, 'output'): self.setup_request(('0.1.3',))
                self.produce()
                edition = self.output / 'editions/0.1.3'
                if mutation == 'bundle': (edition / 'content.zip').write_bytes(b'changed')
                elif mutation == 'sidecar': (edition / 'manifest.json').write_text('{}')
                elif mutation == 'extra': (edition / 'extra').write_text('extra')
                else:
                    file = edition / 'SHA256SUMS'; file.unlink(); file.symlink_to(self.request)
                with self.assertRaises((ValueError, OSError, BadZipFile)): self.produce()

    def test_rehashed_content_cannot_replace_pinned_git_source(self):
        self.setup_request(('0.1.3',)); self.produce()
        folder = self.output / 'editions/0.1.3'; bundle = folder / 'content.zip'
        with ZipFile(bundle) as z: files = {n: z.read(n) for n in z.namelist()}
        files['content/guide.md'] = b'# Substituted guide\n'
        manifest = json.loads(files['manifest.json'])
        manifest['files']['content/guide.md'] = exporter.digest(files['content/guide.md'])
        files['manifest.json'] = handoff.encoded(manifest)
        bundle.unlink(); exporter.write_zip(bundle, files)
        pin = exporter.digest(bundle.read_bytes())
        (folder / 'manifest.json').write_bytes(files['manifest.json'])
        (folder / 'SHA256SUMS').write_text(pin + '  content.zip\n')
        handoff_manifest = json.loads((self.output / 'handoff.json').read_text())
        handoff_manifest['editions'][0]['sha256'] = pin
        (self.output / 'handoff.json').write_bytes(handoff.encoded(handoff_manifest))
        with self.assertRaisesRegex(ValueError, 'pinned source'): self.produce()

    def test_request_bounds_pins_and_source_reference_paths_fail_closed(self):
        self.setup_request(('0.1.3',))
        initial = copy.deepcopy(self.value)
        changes = [lambda r: r.update(format=True), lambda r: r.update(editions=[]),
                   lambda r: r.update(editions=r['editions'] * 33),
                   lambda r: r['catalogue'].update(sha256='0'*64),
                   lambda r: r['editions'][0]['plan'].update(sha256='0'*64),
                   lambda r: r['editions'][0].update(sourceReferences=['../secret']),
                   lambda r: r['editions'][0].update(sourceReferences=['linked.md']),
                   lambda r: r.update(editions=r['editions'] * 2)]
        for change in changes:
            self.value = copy.deepcopy(initial); change(self.value); self.save()
            with self.assertRaises(ValueError): self.produce()
        self.assertFalse(self.output.exists())

    def test_overlap_and_unexpected_work_cannot_delete_inputs(self):
        self.setup_request(('0.1.3',))
        with self.assertRaisesRegex(ValueError, 'separate'):
            handoff.produce(self.request, self.root / 'prepared-0.1.3/nested', self.repo)
        work = self.root / '.handoff.pending.work'; work.mkdir(); (work / 'secret').write_text('preserve')
        with self.assertRaises(ValueError): self.produce()
        self.assertEqual((work / 'secret').read_text(), 'preserve')

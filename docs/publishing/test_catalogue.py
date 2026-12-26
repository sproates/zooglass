"""Catalogue and provenance boundaries without network access or Java builds."""
from copy import deepcopy
from io import BytesIO
import json
from pathlib import Path
import stat
import tempfile
import unittest
from unittest.mock import patch
import warnings
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED

import browser_edition
import catalogue
import export
import prepare


def encoded(value):
    return (json.dumps(value, sort_keys=True) + '\n').encode()


def archive(entries=(('index.html', b'<html>API</html>'),)):
    buffer = BytesIO()
    with ZipFile(buffer, 'w', compression=ZIP_DEFLATED) as output:
        for name, raw in entries: output.writestr(name, raw)
    return buffer.getvalue()


class CatalogueTests(unittest.TestCase):
    def setUp(self):
        self.catalogue = catalogue.load(Path(__file__).with_name('catalogue.json'))

    def test_checked_catalogue_has_four_historical_editions_and_unpublished_candidate(self):
        self.assertIsNone(self.catalogue['latestComplete'])
        self.assertEqual(['published'] * 4 + ['candidate'], [record['status'] for record in self.catalogue['editions']])
        self.assertEqual(catalogue.edition(self.catalogue, '0.1.3')['profiles'], ['embedded'])
        with self.assertRaisesRegex(ValueError, 'Unknown'): catalogue.edition(self.catalogue, '../latest')

    def test_historical_version_cannot_be_admitted_as_combined_candidate(self):
        candidate = catalogue.edition(self.catalogue, '0.1.4')
        # Rename all coordinates, filenames and paths together, leaving a
        # structurally consistent record whose only defect is the release era.
        changed = json.loads(json.dumps(candidate).replace('0.1.4', '0.1.3'))
        with self.assertRaisesRegex(ValueError, '0.1.4'):
            catalogue.check_record(changed)
        for version in ('0.1.4', '0.1.10', '1.0.0'):
            future = json.loads(json.dumps(candidate).replace('0.1.4', version))
            if version != '0.1.4':
                for extension in ('zip', 'tgz'):
                    with self.assertRaises(ValueError):
                        catalogue.check_record(future)
                    name = f'zooglass-browser-{version}.{extension}'
                    future['artifacts'][name] = {'path': 'browser/downloads/' + name, 'sha256': 'b' * 64}
            self.assertEqual(catalogue.check_record(future), future)

    def test_new_version_cannot_be_admitted_as_historical_embedded_release(self):
        historical = catalogue.edition(self.catalogue, '0.1.3')
        changed = json.loads(json.dumps(historical).replace('0.1.3', '0.1.4'))
        with self.assertRaisesRegex(ValueError, 'historical'):
            catalogue.check_record(changed)

    def test_release_identity_excludes_documentation_metadata_but_preserves_product_pins(self):
        record = deepcopy(catalogue.edition(self.catalogue, '0.1.3'))
        identity = catalogue.release_identity(record)
        self.assertEqual(set(identity), {'version', 'status', 'profiles', 'tag', 'publishedAt',
                                        'sourceCommit', 'coordinates', 'artifacts', 'evidence'})
        changed = deepcopy(record)
        changed['documentation'] = {'status': 'complete', 'revision': 'docs-2', 'bundleSha256': 'a' * 64}
        self.assertEqual(catalogue.release_identity(changed), identity)
        with self.assertRaisesRegex(ValueError, 'completion claim'):
            catalogue.check_record(changed)
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / 'catalogue.json'
            changed_catalogue = deepcopy(self.catalogue)
            changed_catalogue['editions'][3] = changed
            path.write_bytes(encoded(changed_catalogue))
            with self.assertRaisesRegex(ValueError, 'completion claim'):
                catalogue.load(path)
        changes = [lambda r: r.update(sourceCommit='b' * 40),
                   lambda r: r.update(profiles=['service', 'embedded']),
                   lambda r: r['artifacts']['zooglass-embedded-0.1.3-javadoc.jar'].update(sha256='c' * 64)]
        for mutate in changes:
            changed = deepcopy(record); mutate(changed)
            self.assertNotEqual(catalogue.release_identity(changed), identity)
        record['artifacts']['zooglass-embedded-0.1.3-javadoc.jar']['sha256'] = 'd' * 64
        self.assertNotEqual(catalogue.release_identity(record), identity)

    def test_strict_schema_profile_coordinates_pins_and_completion(self):
        mutations = [lambda c: c.update(format=True), lambda c: c.update(unknown=1),
                     lambda c: c.update(latestComplete='0.1.3'), lambda c: c.update(latestComplete='0.1.4'),
                     lambda c: c['editions'].append(deepcopy(c['editions'][0])),
                     lambda c: c['editions'][0].update(version='../0.1.0'),
                     lambda c: c['editions'][0].update(sourceCommit='main'),
                     lambda c: c['editions'][0].update(profiles=['service', 'embedded']),
                     lambda c: c['editions'][0]['coordinates'].update(version='0.1.4'),
                     lambda c: c['editions'][0].update(documentation={'status': 'complete'}),
                     lambda c: c['editions'][4].update(tag='v0.1.4'),
                     lambda c: c['editions'][4]['artifacts']['zooglass-0.1.4.jar'].update(path='../service.jar'),
                     lambda c: c['editions'][0]['evidence']['candidate.json'].update(url='https://example.com/candidate.json'),
                     lambda c: c['editions'][0]['evidence']['candidate.json'].update(sha256='invalid')]
        for mutate in mutations:
            with self.subTest(mutation=mutate):
                changed = deepcopy(self.catalogue); mutate(changed)
                with self.assertRaises(ValueError): catalogue.validate(changed)
        for wire in (b'{"a":1,"a":2}', b'{"a":NaN}'):
            with self.assertRaises(ValueError): catalogue.decode(wire)


class PreparationTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.input = self.root / 'inputs'; self.input.mkdir()
        self.output = self.root / 'prepared'
        self.jar = archive()
        cat = catalogue.load(Path(__file__).with_name('catalogue.json'))
        self.record = deepcopy(catalogue.edition(cat, '0.1.3'))
        self.enterContext(patch.object(prepare, 'urlopen', side_effect=AssertionError('Unexpected network access')))
        self.configure()

    def configure(self, candidate=False, version="0.1.4"):
        if candidate:
            cat = catalogue.load(Path(__file__).with_name('catalogue.json'))
            self.record = json.loads(json.dumps(catalogue.edition(cat, '0.1.4')).replace('0.1.4', version))
            for name in catalogue.browser_names(version):
                self.record['artifacts'][name] = {'path': 'browser/downloads/' + name,
                                                  'sha256': catalogue.digest(name.encode())}
        version = self.record['version']
        jar_name = f'zooglass-embedded-{version}-javadoc.jar'
        self.record['artifacts'][jar_name]['sha256'] = catalogue.digest(self.jar)
        payload = {name: self.record['artifacts'][name]['sha256'] for name in catalogue.embedded_names(version)}
        source = {'commit': self.record['sourceCommit'], 'tree': 'd' * 40, 'files': {'Example.java': 'e' * 64}}
        self.candidate = {'format': 1, 'coordinates': self.record['coordinates'], 'payload': payload,
                          'source': source, 'dependencies': {'dependency.jar': 'f' * 64},
                          'inputs': {'runtime.jar': 'a' * 64, 'service.jar': 'b' * 64},
                          'tools': {}, 'qualification': {}}
        if candidate:
            service = f'zooglass-{version}.jar'
            self.record['artifacts'][service]['sha256'] = 'b' * 64
            self.other = {'format': 1, 'version': version, 'tag': 'v' + version, 'status': 'unsigned-unqualified',
                          'source': source, 'tools': {}, 'service': {'file': service, 'sha256': 'b' * 64},
                          'embeddedPayload': payload, 'embeddedManifestSha256': '',
                          'secondEmbeddedManifestSha256': '', 'runtimeSha256': 'a' * 64}
        else:
            self.other = {'format': 1, 'status': 'passed', 'phase': 'published', 'repository': catalogue.MAVEN,
                          'deploymentId': None, 'bundleSha256': 'a' * 64, 'candidateManifestSha256': '',
                          'payload': payload, 'consumerChecks': 11, 'localFixture': False,
                          'dependencies': self.candidate['dependencies'], 'preparationSha256': 'b' * 64}
        self.write_inputs()

    def write_inputs(self):
        raw = encoded(self.candidate)
        pin = catalogue.digest(raw)
        self.record['evidence']['candidate.json']['sha256'] = pin
        if self.record['status'] == 'candidate':
            self.other['embeddedManifestSha256'] = pin
            self.other['secondEmbeddedManifestSha256'] = pin
            name = 'combined.json'
        else:
            self.other['candidateManifestSha256'] = pin
            name = 'public-consumer-report.json'
        other = encoded(self.other)
        self.record['evidence'][name]['sha256'] = catalogue.digest(other)
        blobs = {f'zooglass-embedded-{self.record["version"]}-javadoc.jar': self.jar,
                 'evidence/candidate.json': raw, 'evidence/' + name: other}
        for name, value in blobs.items():
            pin = prepare.selected(self.record)[name]
            relative = pin['path'] if self.record['status'] == 'candidate' else name.rsplit('/', 1)[-1]
            path = self.input / relative; path.parent.mkdir(parents=True, exist_ok=True); path.write_bytes(value)

    def run_prepare(self):
        kwargs = {'candidate': self.input} if self.record['status'] == 'candidate' else {'cache': self.input}
        return prepare.prepare(self.record, self.output, **kwargs)

    def test_browser_edition_binds_inventory_candidate_and_both_downloads(self):
        self.configure(candidate=True, version='0.1.5')
        transfer = self.root / 'browser'
        downloads = transfer / 'downloads'
        downloads.mkdir(parents=True)
        files = {}
        for name in catalogue.browser_names('0.1.5'):
            (downloads / name).write_bytes(name.encode())
            files[name] = {'sha256': self.record['artifacts'][name]['sha256']}
        inventory = {'format': 1, 'version': '0.1.5', 'tag': 'v0.1.5', 'package': '@zooglass/browser',
                     'purpose': 'browser-release-candidate', 'releaseReady': False, 'files': files,
                     'combinedManifestSha256': catalogue.digest(encoded(self.other)),
                     'serviceSha256': self.other['service']['sha256'], 'sourceCommit': self.record['sourceCommit']}
        raw = encoded(inventory)
        (transfer / 'manifest.json').write_bytes(raw)
        previous = Path(__file__).with_name('plans') / '0.1.4.json'
        def derive(pin):
            return browser_edition.edition(self.input, transfer, pin, previous, 'e' * 40)
        with self.assertRaisesRegex(ValueError, 'retained pin'):
            derive('a' * 64)
        record, plan = derive(catalogue.digest(raw))
        self.assertEqual(record, self.record)
        self.assertEqual(1, sum(t['id'] == 'browser-client' for t in plan['topics']))
        with patch.object(export, 'git_file', return_value=b'{{version}}'):
            self.assertEqual(export.edition_file(None, plan, 'guide.md'), b'0.1.5')
            self.assertEqual(export.edition_file(None, plan, 'asset.svg'), b'{{version}}')
        with self.assertRaisesRegex(ValueError, 'browser transfer'):
            self.run_prepare()
        prepare.prepare(record, self.output, candidate=self.input, browser=transfer)
        prepare.verify(self.output, record)
        for name in files:
            (self.output / name).write_bytes(b'changed')
            with self.assertRaises(ValueError):
                prepare.verify(self.output, record)
            (self.output / name).write_bytes(name.encode())
        raw = encoded(inventory | {'combinedManifestSha256': 'a' * 64})
        (transfer / 'manifest.json').write_bytes(raw)
        with self.assertRaisesRegex(ValueError, 'candidate differ'):
            derive(catalogue.digest(raw))

    def test_published_preparation_preserves_original_and_downloads_no_binary(self):
        report = self.run_prepare()
        self.assertEqual(set(report['files']), set(prepare.selected(self.record)))
        self.assertEqual((self.output / 'zooglass-embedded-0.1.3-javadoc.jar').read_bytes(), self.jar)
        self.assertEqual(report, prepare.verify(self.output, self.record))
        with self.assertRaisesRegex(ValueError, 'already exists'): self.run_prepare()
        self.assertEqual(report, prepare.verify(self.output, self.record))

    def test_candidate_chain_is_verified_without_claiming_publication(self):
        self.configure(candidate=True)
        report = self.run_prepare()
        self.assertEqual(report['edition']['status'], 'candidate')
        self.assertNotIn('documentation', report['edition'])
        self.assertEqual(report, prepare.verify(self.output, self.record))

    def test_evidence_claims_fail_even_if_catalogue_pins_are_updated(self):
        original_candidate, original_other = deepcopy(self.candidate), deepcopy(self.other)
        mutations = [lambda: self.candidate['source'].update(commit='c' * 40),
                     lambda: self.candidate.update(payload={}),
                     lambda: self.other.update(status='failed'), lambda: self.other.update(phase='staged'),
                     lambda: self.other.update(localFixture=True), lambda: self.other.update(consumerChecks=0),
                     lambda: self.other.update(dependencies={}), lambda: self.other.update(payload={})]
        for mutate in mutations:
            with self.subTest(mutation=mutate):
                self.candidate, self.other = deepcopy(original_candidate), deepcopy(original_other)
                mutate(); self.write_inputs()
                with self.assertRaises(ValueError): self.run_prepare()
                self.assertFalse(self.output.exists())

    def test_combined_source_service_runtime_and_payload_links(self):
        self.configure(candidate=True)
        original = deepcopy(self.other)
        mutations = [lambda: self.other.update(source={'commit': 'e' * 40}),
                     lambda: self.other['service'].update(sha256='c' * 64),
                     lambda: self.other.update(runtimeSha256='c' * 64),
                     lambda: self.other.update(embeddedPayload={}), lambda: self.other.update(version='0.1.5')]
        for mutate in mutations:
            with self.subTest(mutation=mutate):
                self.other = deepcopy(original); mutate(); self.write_inputs()
                with self.assertRaises(ValueError): self.run_prepare()

    def test_hash_mismatch_and_symlink_fail_without_network_fallback(self):
        jar = self.input / 'zooglass-embedded-0.1.3-javadoc.jar'
        jar.write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError, 'hash mismatch'): self.run_prepare()
        jar.unlink(); target = self.root / 'other.jar'; target.write_bytes(self.jar); jar.symlink_to(target)
        with self.assertRaisesRegex(ValueError, 'Symlink'): self.run_prepare()
        self.assertFalse(self.output.exists())

    def test_prepared_hash_inventory_and_edition_are_checked_offline(self):
        self.run_prepare()
        extra = self.output / 'private.json'; extra.write_text('{}')
        with self.assertRaisesRegex(ValueError, 'inventory'): prepare.verify(self.output, self.record)
        extra.unlink()
        jar = self.output / 'zooglass-embedded-0.1.3-javadoc.jar'; jar.write_bytes(b'changed')
        manifest = json.loads((self.output / 'manifest.json').read_text())
        manifest['files'][jar.name] = catalogue.digest(b'changed')
        (self.output / 'manifest.json').write_bytes(encoded(manifest))
        with self.assertRaisesRegex(ValueError, 'hash mismatch'): prepare.verify(self.output, self.record)
        changed = deepcopy(self.record); changed['sourceCommit'] = 'a' * 40
        with self.assertRaisesRegex(ValueError, 'edition mismatch'): prepare.verify(self.output, changed)

    def test_published_network_preparation_fetches_only_three_pinned_inputs(self):
        calls = []
        class Response(BytesIO):
            def geturl(self): return 'https://release-assets.githubusercontent.com/pinned-input'
        def download(url, *, timeout):
            calls.append(url)
            self.assertEqual(timeout, 60)
            return Response((self.input / url.rsplit('/', 1)[-1]).read_bytes())
        with patch.object(prepare, 'urlopen', side_effect=download):
            report = prepare.prepare(self.record, self.output)
        self.assertEqual(len(calls), 3)
        self.assertEqual(set(calls), {pin['url'] for pin in prepare.selected(self.record).values()})
        self.assertEqual(report, prepare.verify(self.output, self.record))

    def test_rehashed_public_report_must_still_pin_retained_candidate(self):
        self.other['candidateManifestSha256'] = '0' * 64
        raw = encoded(self.other)
        (self.input / 'public-consumer-report.json').write_bytes(raw)
        self.record['evidence']['public-consumer-report.json']['sha256'] = catalogue.digest(raw)
        with self.assertRaisesRegex(ValueError, 'provenance chain'): self.run_prepare()

    def test_explicit_mode_and_missing_cache_do_not_fall_back(self):
        with self.assertRaises(ValueError): prepare.prepare(self.record, self.output, candidate=self.input)
        (self.input / 'candidate.json').unlink()
        with self.assertRaises(FileNotFoundError): self.run_prepare()
        self.configure(candidate=True)
        with self.assertRaises(ValueError): prepare.prepare(self.record, self.output)
        with self.assertRaises(ValueError): prepare.prepare(self.record, self.input / 'output', candidate=self.input)


class ArchiveTests(unittest.TestCase):
    def test_traversal_duplicates_symlinks_and_file_collisions(self):
        unsafe = ['../index.html', '/index.html', 'a\\index.html', 'C:/index.html', 'a//index.html']
        for name in unsafe:
            with self.subTest(path=name), self.assertRaises(ValueError):
                prepare.validate_javadoc(archive((('index.html', b'ok'), (name, b'bad'))))
        with warnings.catch_warnings():
            warnings.simplefilter('ignore', UserWarning)
            duplicate = archive((('index.html', b'one'), ('index.html', b'two')))
        with self.assertRaisesRegex(ValueError, 'Duplicate'): prepare.validate_javadoc(duplicate)
        link = ZipInfo('link'); link.create_system = 3; link.external_attr = (stat.S_IFLNK | 0o777) << 16
        with self.assertRaisesRegex(ValueError, 'Special'):
            prepare.validate_javadoc(archive((('index.html', b'ok'), (link, b'target'))))
        with self.assertRaisesRegex(ValueError, 'collision'):
            prepare.validate_javadoc(archive((('index.html', b'ok'), ('a', b'file'), ('a/b', b'child'))))

    def test_bounded_expansion_and_entry_count(self):
        raw = archive((('index.html', b'x' * 2000),))
        self.assertLess(len(raw), 500)
        with patch.object(prepare, 'MAX_BYTES', 500), self.assertRaisesRegex(ValueError, 'expanded'):
            prepare.validate_javadoc(raw)
        raw = archive(tuple((f'f{i}', b'') for i in range(10001)))
        with self.assertRaisesRegex(ValueError, 'entry count'): prepare.validate_javadoc(raw)


if __name__ == '__main__': unittest.main()

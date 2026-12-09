"""Metadata and packaging checks; no builds, downloads or publication."""
from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

import candidate
from coordinates import release_tag, render_pom
from prepare_candidate import build_properties

COMMIT = 'a' * 40


def fixture_jar(path, version='0.1.4', commit=COMMIT, extra=None):
    entries = {
        'META-INF/MANIFEST.MF': (
            'Manifest-Version: 1.0\r\n'
            'Main-Class: org.springframework.boot.loader.launch.JarLauncher\r\n'
            'Start-Class: io.zooglass.ZooGlassApplication\r\n'
            f'Implementation-Version: {version}\r\nZooGlass-Source-Commit: {commit}\r\n').encode(),
        'META-INF/maven/io.zooglass/zooglass/pom.properties':
            f'groupId=io.zooglass\nartifactId=zooglass\nversion={version}\n'.encode(),
        'org/springframework/boot/loader/launch/JarLauncher.class': b'fixture-loader',
        'BOOT-INF/classes/io/zooglass/ZooGlassApplication.class': b'fixture-app'}
    entries.update(extra or {})
    with ZipFile(path, 'w') as jar:
        for name, content in entries.items():
            jar.writestr(name, content)


class MetadataTests(unittest.TestCase):
    def test_tags_preserve_historical_releases_and_use_common_future_versions(self):
        for version in ('0.1.0', '0.1.1', '0.1.2', '0.1.3'):
            self.assertEqual(release_tag(version), 'embedded-v' + version)
            self.assertIn(('<tag>embedded-v' + version + '</tag>').encode(), render_pom(version))
        self.assertEqual(release_tag('0.1.4'), 'v0.1.4')
        self.assertIn(b'<tag>v0.1.4</tag>', render_pom('0.1.4'))
        self.assertEqual(release_tag('0.1.0-SNAPSHOT'), 'HEAD')

    def test_combined_versions_reject_historical_or_invalid_identity(self):
        for version in ('0.1.0', '0.1.3', '0.0.9', '0.1.4-SNAPSHOT', '0.1.4\n', '../1.0.0'):
            with self.subTest(version=version), self.assertRaises(ValueError):
                candidate.common_version(version)
        self.assertEqual(candidate.common_version('1.0.0'), '1.0.0')

    def test_build_properties_pin_version_source_and_time_without_building(self):
        self.assertEqual(build_properties('0.1.4', COMMIT, '1700000000'),
                         ['-Drevision=0.1.4', '-Dzooglass.sourceCommit=' + COMMIT,
                          '-Dproject.build.outputTimestamp=1700000000'])

    def test_development_coordinates_and_output_paths_are_preserved(self):
        import xml.etree.ElementTree as ET
        pom = ET.parse(candidate.EMBEDDED.parent / 'pom.xml')
        ns = {'m': 'http://maven.apache.org/POM/4.0.0'}
        self.assertEqual(pom.findtext('m:version', namespaces=ns), '${revision}')
        self.assertEqual(pom.findtext('m:properties/m:revision', namespaces=ns), '0.1.0-SNAPSHOT')
        self.assertEqual(pom.findtext('m:build/m:finalName', namespaces=ns), 'zooglass')

    def test_service_metadata_and_absence_of_simulation_hooks(self):
        with tempfile.TemporaryDirectory() as temporary:
            jar = Path(temporary) / 'service.jar'
            fixture_jar(jar)
            candidate.verify_service(jar, '0.1.4', COMMIT)
            for version, commit, extra in (
                    ('0.1.3', COMMIT, None), ('0.1.4', 'b' * 40, None),
                    ('0.1.4', COMMIT, {'BOOT-INF/classes/io/zooglass/simulation/HostTimingProbe.class': b'x'}),
                    ('0.1.4', COMMIT, {'META-INF/MANIFEST.MF': b'Main-Class: wrong\n'})):
                fixture_jar(jar, version, commit, extra)
                with self.subTest(version=version, commit=commit, extra=extra), self.assertRaises(ValueError):
                    candidate.verify_service(jar, '0.1.4', COMMIT)


class PackagingTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.first, self.second = self.root / 'first', self.root / 'second'
        for path in (self.first, self.second):
            (path / 'inputs').mkdir(parents=True)
        fixture_jar(self.first / 'inputs/service.jar')
        (self.second / 'inputs/service.jar').write_bytes((self.first / 'inputs/service.jar').read_bytes())
        self.manifest = {'coordinates': {'version': '0.1.4'}, 'source': {'commit': COMMIT},
                         'tools': {'java': 'fixture'}, 'payload': {'embedded.jar': 'e' * 64},
                         'inputs': {'service.jar': candidate.digest(self.first / 'inputs/service.jar'),
                                    'runtime.jar': 'r' * 64}}
        for path in (self.first, self.second):
            (path / 'manifest.json').write_text(json.dumps(self.manifest))
        # Isolate new packaging contracts; existing embedded verifier has its own real-artifact suite.
        self.verify = self.enterContext(patch.object(candidate, 'verify_candidate', return_value=self.manifest))
        self.enterContext(patch.object(candidate, 'compare_candidates', return_value={'payload': self.manifest['payload']}))

    def test_packages_exact_bytes_and_verifies_manifest_and_inventory(self):
        output = self.root / 'combined'
        result = candidate.assemble(self.first, self.second, output)
        self.assertEqual(result['tag'], 'v0.1.4')
        self.assertEqual(result['status'], 'unsigned-unqualified')
        self.assertEqual((output / 'zooglass-0.1.4.jar').read_bytes(), (self.first / 'inputs/service.jar').read_bytes())
        candidate.verify(output, self.first, self.second)
        (output / 'unexpected').write_text('extra')
        with self.assertRaisesRegex(ValueError, 'inventory'):
            candidate.verify(output, self.first, self.second)

    def test_changed_service_hash_fails_even_when_embedded_payloads_match(self):
        changed = deepcopy(self.manifest)
        changed['inputs']['service.jar'] = 'f' * 64
        self.verify.side_effect = [self.manifest, changed]
        with self.assertRaisesRegex(ValueError, 'not reproducible'):
            candidate.describe(self.first, self.second)

    def test_modified_distribution_or_manifest_fails(self):
        output = self.root / 'combined'
        candidate.assemble(self.first, self.second, output)
        jar = output / 'zooglass-0.1.4.jar'
        original = jar.read_bytes()
        jar.write_bytes(original + b'changed')
        with self.assertRaisesRegex(ValueError, 'bytes changed'):
            candidate.verify(output, self.first, self.second)
        jar.write_bytes(original)
        value = json.loads((output / 'manifest.json').read_text())
        value['source']['commit'] = 'b' * 40
        (output / 'manifest.json').write_text(json.dumps(value))
        with self.assertRaisesRegex(ValueError, 'manifest differs'):
            candidate.verify(output, self.first, self.second)

    def test_existing_or_overlapping_destination_is_rejected(self):
        for output in (self.first, self.first / 'combined'):
            with self.subTest(output=output), self.assertRaises(ValueError):
                candidate.assemble(self.first, self.second, output)


if __name__ == '__main__':
    unittest.main()

"""Offline release-document contracts; no Java build, credentials or downloads."""
from pathlib import Path
import unittest

from release_javadoc import VERSION_TOKEN, package_source, verify_package


def page(version='0.1.4', dependency_version=None):
    return (f'<html><head><meta charset="utf-8"></head><body>'
            f'<span id="release-version">{version}</span>'
            '<pre id="release-dependency"><code>&lt;dependency&gt;\n'
            '&lt;groupId&gt;io.zooglass&lt;/groupId&gt;\n'
            '&lt;artifactId&gt;zooglass-embedded&lt;/artifactId&gt;\n'
            f'&lt;version&gt;{dependency_version or version}&lt;/version&gt;\n'
            '&lt;/dependency&gt;</code></pre><p>Available since 0.1.3.</p></body></html>').encode()


class ReleaseJavadocTests(unittest.TestCase):
    def test_preparation_resolves_only_current_slots_and_preserves_history(self):
        source = (Path(__file__).resolve().parents[1] / 'src/main/java/io/zooglass/embedded/package-info.java').read_text()
        for version in ['0.1.4', '0.2.7', '1.0.0']:
            result = package_source(source, version)
            self.assertIn(f'<version>{version}</version>', result)
            self.assertIn(f'id="release-version">{version}</span>', result)
            self.assertIn('available since 0.1.3.', result)
            self.assertNotIn(VERSION_TOKEN, result)
        self.assertEqual(source.count(VERSION_TOKEN), 2)

    def test_missing_or_extra_source_slots_fail_closed(self):
        for source in ['old hardcoded 0.1.3', VERSION_TOKEN, VERSION_TOKEN * 3]:
            with self.assertRaises(ValueError):
                package_source(source, '0.1.4')

    def test_current_coordinates_allow_historical_since_version(self):
        verify_package(page(), '0.1.4')
        verify_package(page('1.2.3'), '1.2.3')

    def test_nested_markup_and_void_elements_do_not_capture_following_prose(self):
        document = page().replace(b'>0.1.4</span>', b'><strong>0.1.4</strong><br></span>')
        document = document.replace(b'</code></pre>', b'</code><br></pre><hr><p>Outside coordinates</p>')
        verify_package(document, '0.1.4')

    def test_stale_setup_and_dependency_versions_are_independently_rejected(self):
        for document in [page('0.1.3'), page('0.1.3', '0.1.4'), page('0.1.4', '0.1.3')]:
            with self.subTest(document=document), self.assertRaisesRegex(ValueError, 'differs|differ'):
                verify_package(document, '0.1.4')

    def test_absent_duplicate_unresolved_and_wrong_coordinates_are_rejected(self):
        for document in [b'<html>Old 0.1.3 documentation</html>', page() + page(),
                         page(VERSION_TOKEN), page().replace(b'io.zooglass', b'wrong.group'),
                         page().replace(b'zooglass-embedded', b'wrong-library'),
                         page().replace(b'&lt;dependency&gt;', b'not xml')]:
            with self.subTest(document=document), self.assertRaises(ValueError):
                verify_package(document, '0.1.4')


if __name__ == '__main__':
    unittest.main()

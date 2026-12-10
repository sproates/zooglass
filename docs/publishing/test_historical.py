"""Guard version-specific setup and API isolation in the historical export plans."""
import json
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[2]


class HistoricalEditionTests(unittest.TestCase):
    def test_each_edition_has_correct_setup_and_complete_embedded_topics(self):
        required = {'getting-started', 'tutorial', 'lifecycle', 'subscriptions', 'controls',
                    'configuration-profiles', 'configuration', 'publications',
                    'source-progress', 'fact-collections', 'sqlite-storage'}
        for version in ('0.1.0', '0.1.1', '0.1.2', '0.1.3'):
            with self.subTest(version=version):
                plan = json.loads((ROOT / f'docs/publishing/plans/{version}.json').read_text())
                self.assertEqual(plan['version'], version)
                self.assertTrue(plan['retrospective'])
                self.assertEqual({t['profile'] for t in plan['topics']}, {'embedded'})
                self.assertTrue(required.issubset({t['id'] for t in plan['topics']}))
                setup = next(t for t in plan['topics'] if t['id'] == 'getting-started')
                self.assertIn(f'<version>{version}</version>', (ROOT / setup['source']).read_text())

    def test_registration_instructions_are_only_exported_for_the_shipped_api(self):
        for version in ('0.1.0', '0.1.1', '0.1.2', '0.1.3'):
            with self.subTest(version=version):
                plan = json.loads((ROOT / f'docs/publishing/plans/{version}.json').read_text())
                content = '\n'.join((ROOT / t['source']).read_text() for t in plan['topics'])
                self.assertEqual('runtime.registerView(' in content, version == '0.1.3')
                self.assertEqual(any(t['id'] == 'registration' for t in plan['topics']), version == '0.1.3')
                self.assertNotIn('<version>0.1.4</version>', content)


if __name__ == '__main__':
    unittest.main()

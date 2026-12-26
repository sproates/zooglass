"""Exercise the real on-disk journal with a simulated registry and signed inputs."""
from hashlib import sha256
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import npm_publication as npm
from test_npm_registry import archive


class PublicationTests(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.journal = Path(root.name) / 'release'
        directory = Path(root.name) / 'transfer'
        (directory / 'downloads').mkdir(parents=True)
        self.raw = archive()
        self.file = directory / 'downloads' / 'zooglass-browser-0.1.5.tgz'
        self.file.write_bytes(self.raw)
        self.inputs = dict(directory=directory, browser_pin='b'*64, package_pin='a'*64,
                           assets_pin='c'*64, account='alice', previous_tags={'latest': '0.1.4'})
        manifest = {'version': '0.1.5', 'signedPackageSha256': 'a'*64,
                    'files': {self.file.name: {'bytes': len(self.raw), 'sha256': sha256(self.raw).hexdigest()}}}
        self.enterContext(patch.object(npm.browser_candidate, 'verify', return_value=manifest))
        self.owner = self.enterContext(patch.object(npm, 'check_owner'))
        self.observed = ({'latest': '0.1.4'}, False)
        self.published = ({'latest': '0.1.4', 'candidate': '0.1.5'}, True)
        self.promoted = ({'latest': '0.1.5', 'candidate': '0.1.5'}, True)
        self.enterContext(patch.object(npm.registry, 'observe', side_effect=lambda v, raw: self.observed))
        self.publish = self.enterContext(patch.object(npm.registry, 'publish'))
        self.promote = self.enterContext(patch.object(npm.registry, 'promote'))
        self.identity, _ = npm.plan(**self.inputs)

    def advance(self, operation='npm-publish', evidence='e'*64):
        def verify(stage):
            self.assertEqual(stage, operation)
            self.assertTrue((self.journal.parent / '.latest-promotion.lock').exists())
            return evidence
        return npm.advance(self.journal, **self.inputs, operation=operation, verify_prerequisites=verify,
                           approval_pin=npm.approval_digest(operation, self.identity, 'e'*64))

    def test_lost_responses_resume_without_duplicate_writes(self):
        for operation, write, after in [('npm-publish', self.publish, self.published),
                                        ('npm-latest', self.promote, self.promoted)]:
            def lose_response(*args):
                self.assertTrue((self.journal / (operation + '.intent.json')).exists())
                raise TimeoutError()
            write.side_effect = lose_response
            with self.assertRaises(TimeoutError):
                self.advance(operation)
            with self.assertRaisesRegex(ValueError, 'Unresolved'):
                self.advance(operation)
            self.observed = after
            self.assertEqual(self.advance(operation)['tags'], after[0])
            self.advance(operation)
            self.assertEqual(write.call_count, 1)
        self.publish.assert_called_once_with('0.1.5', self.raw)
        self.promote.assert_called_once_with('0.1.5')
        self.observed = self.published
        with self.assertRaisesRegex(ValueError, 'Unresolved'):
            self.advance('npm-latest')

    def test_first_publish_and_tag_readback(self):
        self.inputs['previous_tags'] = {}
        self.identity, _ = npm.plan(**self.inputs)
        self.observed = ({}, False)
        self.publish.side_effect = lambda *_: setattr(self, 'observed', ({'candidate': '0.1.5'}, True))
        self.promote.side_effect = lambda *_: setattr(self, 'observed', self.promoted)
        self.assertEqual(self.advance()['tags'], {'candidate': '0.1.5'})
        self.assertEqual(self.advance('npm-latest')['tags'], self.promoted[0])
        self.owner.assert_called_with('alice')

    def test_changed_prerequisites_and_ownership(self):
        with self.assertRaisesRegex(ValueError, 'approval'):
            self.advance(evidence='d'*64)
        self.owner.side_effect = ValueError('changed owner')
        with self.assertRaisesRegex(ValueError, 'changed owner'):
            self.advance()
        self.file.write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError, 'Changed npm transfer'):
            self.advance()
        self.publish.assert_not_called()

    def test_unexpected_state_and_missing_evidence(self):
        for self.observed in (self.published, self.promoted, ({}, False)):
            with self.assertRaisesRegex(ValueError, 'prior'):
                self.advance()
        with self.assertRaises(FileNotFoundError):
            self.advance('npm-latest')
        self.publish.assert_not_called()
        self.promote.assert_not_called()

    def test_unconfirmed_result_and_tampered_intent(self):
        with self.assertRaisesRegex(ValueError, 'Unconfirmed'):
            self.advance()
        self.observed = self.published
        (self.journal / 'npm-publish.intent.json').write_text('{}')
        with self.assertRaisesRegex(ValueError, 'Conflicting'):
            self.advance()
        self.assertEqual(self.publish.call_count, 1)


if __name__ == '__main__':
    unittest.main()

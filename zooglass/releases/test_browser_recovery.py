"""Interrupted publication with a synthetic registry and an optional signed fixture."""
import copy
from hashlib import sha256
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from browser_recovery import BrowserRecovery, integrity
from test_coordination import FixtureBackend, PIN, SOURCE, interrupt


class BrowserFixture(FixtureBackend):
    def __init__(self, downloads, previous):
        super().__init__()
        self.files = {p.name: p.read_bytes() for p in downloads.iterdir() if p.suffix in ('.zip', '.tgz')}
        self.state = {'registry': 'https://registry.npmjs.org/', 'role': 'owner', 'account': 'publisher',
                      'tags': previous.copy(), 'tarball': None, 'integrity': None}

    def registry(self, package, version):
        return copy.deepcopy({'name': package, 'version': version, **self.state})

    def publish(self, package, version, tag, raw):
        self.before('npm-publish', version)
        self.calls.append('npm-publish')
        self.state.update(tarball=raw, integrity=integrity(raw))
        self.state['tags'][tag] = version
        self.after('npm-publish', version)

    def promote(self, package, version):
        self.before('npm-latest', version)
        self.calls.append('npm-latest')
        self.state['tags']['latest'] = version
        self.after('npm-latest', version)

    def download(self, stage, name):
        return self.files[name]


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.downloads = self.root / 'downloads'
        self.downloads.mkdir()
        self.files = {}
        for extension in ('tgz', 'zip'):
            path = self.downloads / ('zooglass-browser-0.1.6.' + extension)
            data = extension.encode()
            path.write_bytes(data)
            self.files[path.name] = {'bytes': len(data), 'sha256': sha256(data).hexdigest()}
        self.signed = {'version': '0.1.6', 'tag': 'v0.1.6', 'sourceCommit': SOURCE,
                       'primaryFingerprint': 'A' * 40, 'status': 'signed-local-qualified',
                       'pending': ['docs'], 'releaseReady': False,
                       'files': {'combined-candidate.json': 'c' * 64, 'service/zooglass-0.1.6.jar': 'd' * 64,
                                 'embedded/evidence/public-key.asc': 'f' * 64}}
        self.browser = {'version': '0.1.6', 'sourceCommit': SOURCE, 'primaryFingerprint': 'A' * 40,
                        'signedPackageSha256': PIN, 'combinedManifestSha256': 'c' * 64,
                        'serviceSha256': 'd' * 64, 'keySha256': 'f' * 64, 'files': self.files}
        self.enterContext(patch('browser_candidate.verify', return_value=self.browser))
        self.previous = {'latest': '0.1.5', 'candidate': '0.1.5'}
        self.backend = BrowserFixture(self.downloads, self.previous)
        self.owner = self.make()

    def make(self):
        return BrowserRecovery(self.root / 'journal', PIN, lambda pin: self.signed, self.backend,
                               directory=self.root, browser_pin='e' * 64, account='publisher',
                               previous_tags=self.previous)

    def through(self, last):
        for stage in self.owner.stages:
            self.owner.advance(stage)
            if stage == last:
                return
        self.fail('Unknown stage')

    def test_lost_response_at_every_step_and_prior_tags_retained(self):
        def check(stage, _):
            intent = json.loads((self.owner.journal / (stage + '.intent.json')).read_text())
            self.assertEqual(self.previous, intent['npm']['previousTags'])
            self.assertEqual('candidate', intent['npm']['tag'])
            self.assertEqual(self.files, intent['archives'])
            if stage != 'closeout':
                self.assertEqual('0.1.5', self.backend.state['tags']['latest'])
        self.backend.before = check
        self.backend.after = interrupt
        for stage in self.owner.stages:
            with self.subTest(stage=stage):
                with self.assertRaises(TimeoutError):
                    self.owner.advance(stage)
                self.owner = self.make()
                self.owner.advance(stage)
        self.assertEqual(list(self.owner.stages), self.backend.calls)
        self.assertEqual({'latest': '0.1.6', 'candidate': '0.1.6'}, self.backend.state['tags'])

    def test_unobserved_attempt_never_replays_a_write(self):
        self.through('central-public-verify')
        for stage in ('npm-publish', 'npm-latest'):
            self.backend.before = interrupt
            with self.assertRaises(TimeoutError):
                self.owner.advance(stage)
            self.backend.before = lambda *_: None
            with self.assertRaisesRegex(ValueError, 'Ambiguous'):
                self.make().advance(stage)
            self.assertNotIn(stage, self.backend.calls)
            if stage == 'npm-publish':
                self.backend.publish('@zooglass/browser', '0.1.6', 'candidate', b'tgz')
                self.through('github-latest')

    def test_refuse_unowned_version(self):
        self.through('central-public-verify')
        self.backend.publish('@zooglass/browser', '0.1.6', 'candidate', b'tgz')
        with self.assertRaisesRegex(ValueError, 'matching intent'):
            self.owner.advance('npm-publish')

    def test_drift_blocks_github_even_after_verified_publication(self):
        self.through('npm-publish')
        for change in ({'account': 'another'}, {'role': 'member'}, {'registry': 'other'},
                       {'name': 'other'}, {'version': '0.1.4'}, {'integrity': 'changed'},
                       {'tarball': b'different'}, {'tags': {'candidate': '0.1.6', 'latest': '0.1.6'}},
                       {'tags': {'latest': '0.1.5'}}, {'tags': dict(self.backend.state['tags'], other='0.1.5')}):
            with self.subTest(change=change), patch.dict(self.backend.state, change), self.assertRaises(ValueError):
                self.make().advance('github-publish')
        self.assertNotIn('github-publish', self.backend.calls)

    def test_changed_downloads_and_pointers_block_promotion(self):
        self.through('github-latest')
        for name in self.files:
            with patch.dict(self.backend.files, {name: b'changed'}), self.assertRaisesRegex(ValueError, 'download'):
                self.make().advance('npm-latest')
        self.backend.latest['website'] = None
        with self.assertRaisesRegex(ValueError, 'pointers changed'):
            self.owner.advance('npm-latest')
        self.assertNotIn('npm-latest', self.backend.calls)

    def test_mixed_inputs_and_changed_local_tarball_fail_before_writing(self):
        for key in ('sourceCommit', 'version', 'signedPackageSha256', 'primaryFingerprint',
                    'combinedManifestSha256', 'serviceSha256', 'keySha256'):
            with patch.dict(self.browser, {key: 'bad'}), self.assertRaisesRegex(ValueError, 'transfer'):
                self.owner.advance('central-stage')
        (self.downloads / 'zooglass-browser-0.1.6.tgz').write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError, 'archive changed'):
            self.make()
        self.assertFalse(self.backend.calls)

    def test_publish_shares_promotion_lock_and_checks_prior_tags(self):
        self.through('central-public-verify')
        lock = self.owner.root / '.promotion.lock'
        lock.touch()
        with self.assertRaisesRegex(ValueError, 'locked'):
            self.owner.advance('npm-publish')
        lock.unlink()
        self.backend.state['tags']['candidate'] = '0.1.4'
        with self.assertRaisesRegex(ValueError, 'metadata'):
            self.owner.advance('npm-publish')
        self.assertNotIn('npm-publish', self.backend.calls)

    def test_stale_release_or_different_journal_identity_is_refused(self):
        self.through('central-stage')
        self.previous['latest'] = '0.1.6'
        with self.assertRaisesRegex(ValueError, 'stale'):
            self.make()
        self.previous['latest'] = '0.1.4'
        with self.assertRaisesRegex(ValueError, 'different package'):
            self.make().advance('staged-consumer')

    def test_closeout_requires_observed_latest_and_numbered_verification(self):
        self.through('docs-deploy')
        with self.assertRaises(ValueError):
            self.owner.advance('website-latest')
        for stage in ('docs-verify', 'website-latest', 'github-latest', 'npm-latest'):
            self.owner.advance(stage)
        self.backend.state['tags']['latest'] = '0.1.5'
        with self.assertRaises(ValueError):
            self.owner.advance('closeout')
        self.assertNotIn('closeout', self.backend.calls)


@unittest.skipUnless(os.environ.get('ZOOGLASS_PACKAGE_REHEARSAL'), 'Requires a prepared browser rehearsal')
class SignedRecovery(unittest.TestCase):
    def test_first_publication_and_offline_install_of_observed_bytes(self):
        from signed_package import verify_package
        from clients.browser.release.consumer import check_consumer

        root = Path(os.environ['ZOOGLASS_PACKAGE_REHEARSAL'])
        ref = json.loads((root / 'reference.json').read_text())
        self.assertEqual('local-rehearsal-only', ref['purpose'])
        package = root / 'package'
        def verify(pin):
            return verify_package(package, pin, package / 'embedded/evidence/public-key.asc', ref['primaryFingerprint'])
        browser = root / 'browser'
        backend = BrowserFixture(browser / 'downloads', {})
        temp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        owner = BrowserRecovery(temp / 'journal', ref['packageManifestSha256'], verify, backend,
                                directory=browser, browser_pin=ref['browserManifestSha256'],
                                account='publisher', previous_tags={})
        def install(stage, identity):
            if stage == 'browser-public-verify':
                archive = temp / 'observed.tgz'
                archive.write_bytes(backend.state['tarball'])
                check_consumer(temp / 'consumer', archive, identity['version'])
        backend.before = install
        for stage in owner.stages:
            owner.advance(stage)
        self.assertEqual(owner.identity['version'], backend.state['tags']['latest'])
        self.assertEqual(list(owner.stages), backend.calls)


if __name__ == '__main__':
    unittest.main(verbosity=2)

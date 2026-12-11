"""Editorial changes preserve signed assets and never retry ambiguous writes."""
from copy import deepcopy
from hashlib import sha256
import json
import unittest
from unittest.mock import patch

from edit_release_page import edit
from release_page import load_revision
from public_service import public_identity
import test_github_publication as publication_tests
from test_github_publication import GitHubFixture


class EditorialGitHub(GitHubFixture):
    def get_public_release(self, tag): return deepcopy(self.release)
    def get_public_tag(self, tag): return self.tag
    def list_public_assets(self, identifier): return self.list_assets(identifier)
    def get_latest(self): return deepcopy(self.release)

    def edit_release_body(self, identifier, tag, body):
        if tag != self.release['tag_name']:
            raise AssertionError('Editorial update must preserve tag')
        self.begin('edit')
        self.release['body'] = body
        self.end('edit')


class EditorialTests(unittest.TestCase):
    def setUp(self):
        publication_tests.PublicationTests.setUp(self)
        self.client = EditorialGitHub()
        self.publisher = publication_tests.PublicationTests.publication(self)
        self.publisher.prepare_draft()
        self.publisher.publish()
        self.client.release['published_at'] = '2026-12-11T00:00:00Z'
        self.pages = self.root / 'pages'
        self.pages.mkdir()
        self.previous = self.files['release-notes.md']
        self.body = b'# Start here\nDownload the service or use the library.\n'
        (self.pages / 'previous.md').write_bytes(self.previous)
        (self.pages / 'body.md').write_bytes(self.body)
        self.record = {'format': 1, 'purpose': 'release-page-editorial-revision',
            'repository': 'sproates/zooglass', 'releaseId': 42, 'tag': 'v0.1.4',
            'sourceCommit': 'a' * 40, 'assetsManifestSha256': self.pin,
            'originalNotesSha256': sha256(self.previous).hexdigest(),
            'previousBody': {'path': 'previous.md', 'sha256': sha256(self.previous).hexdigest()},
            'body': {'path': 'body.md', 'sha256': sha256(self.body).hexdigest()}}
        self.revision_path = self.pages / 'revision.json'
        self.save_revision()
        self.editorial_journal = self.root / 'editorial'

    write_manifest = publication_tests.PublicationTests.write_manifest

    def save_revision(self):
        raw = json.dumps(self.record).encode()
        self.revision_path.write_bytes(raw)
        self.revision_pin = sha256(raw).hexdigest()

    def run_edit(self):
        return edit(self.revision_path, self.revision_pin, self.assets, self.pin,
                    self.journal, self.editorial_journal,
                    approved_revision_pin=self.revision_pin, client=self.client)

    def test_edit_changes_only_body_and_reconciles_without_second_write(self):
        assets = deepcopy(self.client.assets)
        release = deepcopy(self.client.release)
        result = self.run_edit()
        self.assertEqual(self.client.release, release | {'body': self.body.decode()})
        self.assertEqual(self.client.assets, assets)
        self.assertEqual(result['status'], 'edited')
        self.assertEqual(self.run_edit(), result)
        self.assertEqual(self.client.calls.count('edit'), 1)
        self.assertEqual((self.assets / 'release-notes.md').read_bytes(), self.previous)
        with self.assertRaises(ValueError): self.publisher.verify_published()
        revision = load_revision(self.revision_path, self.revision_pin)
        self.publisher.verify_published(body=revision.current)
        public_identity(self.client, self.manifest, self.previous.decode(),
                        assets_pin=self.pin, body=revision.current)
        with self.assertRaises(ValueError):
            public_identity(self.client, self.manifest, self.previous.decode())

    def test_lost_response_reconciles_success_without_repeating_patch(self):
        self.client.fail_after = 'edit'
        with self.assertRaises(TimeoutError): self.run_edit()
        self.assertTrue((self.editorial_journal / 'intent.json').exists())
        self.assertFalse((self.editorial_journal / 'result.json').exists())
        self.assertEqual(self.run_edit()['status'], 'edited')
        self.assertEqual(self.client.calls.count('edit'), 1)

    def test_failure_before_mutation_is_not_retried(self):
        self.client.fail_before = 'edit'
        with self.assertRaises(TimeoutError): self.run_edit()
        with self.assertRaisesRegex(ValueError, 'Ambiguous'): self.run_edit()
        self.assertEqual(self.client.calls.count('edit'), 1)

    def test_unknown_predecessor_is_never_overwritten(self):
        self.client.release['body'] = 'Somebody else edited this'
        with self.assertRaisesRegex(ValueError, 'predecessor'): self.run_edit()
        self.assertNotIn('edit', self.client.calls)

    def test_wrong_bound_identity_fails_before_mutation(self):
        original = deepcopy(self.record)
        for key, value in [('releaseId', 43), ('tag', 'v0.1.5'), ('sourceCommit', 'c' * 40),
                           ('assetsManifestSha256', 'd' * 64), ('originalNotesSha256', 'e' * 64)]:
            with self.subTest(key=key):
                self.record = original | {key: value}
                self.save_revision()
                with self.assertRaises(ValueError): self.run_edit()
                self.assertNotIn('edit', self.client.calls)

    def test_asset_tampering_is_rejected_before_and_after_edit(self):
        original = self.client.assets['service.zip']['data']
        self.client.assets['service.zip']['data'] = b'altered'
        with self.assertRaises(ValueError): self.run_edit()
        self.assertNotIn('edit', self.client.calls)
        self.client.assets['service.zip']['data'] = original
        edit_body = self.client.edit_release_body
        def tamper(identifier, tag, body):
            edit_body(identifier, tag, body)
            self.client.assets['service.zip']['data'] = b'altered'
        with patch.object(self.client, 'edit_release_body', side_effect=tamper):
            with self.assertRaises(ValueError): self.run_edit()
        self.assertFalse((self.editorial_journal / 'result.json').exists())

    def test_latest_change_is_rejected_without_success_record(self):
        latest = self.client.get_latest
        def changed():
            value = latest()
            return value | {'id': 99, 'tag_name': 'v0.1.5'} if 'edit' in self.client.calls else value
        with patch.object(self.client, 'get_latest', side_effect=changed):
            with self.assertRaisesRegex(ValueError, 'Latest'): self.run_edit()
        self.assertFalse((self.editorial_journal / 'result.json').exists())

    def test_bounded_stale_visibility_preserves_intent_and_can_reconcile(self):
        public = self.client.get_public_release
        def stale(tag):
            value = public(tag)
            return value | {'body': self.previous.decode()} if 'edit' in self.client.calls else value
        with patch.object(self.client, 'get_public_release', side_effect=stale), patch('time.sleep') as sleep:
            with self.assertRaisesRegex(ValueError, 'not visible'): self.run_edit()
            self.assertEqual(sleep.call_count, 4)
        self.assertEqual(self.run_edit()['status'], 'edited')
        self.assertEqual(self.client.calls.count('edit'), 1)

    def test_conflicting_post_write_body_is_not_polled_away(self):
        edit_body = self.client.edit_release_body
        def conflict(identifier, tag, body):
            edit_body(identifier, tag, body)
            self.client.release['body'] = 'Conflicting edit'
        with patch.object(self.client, 'edit_release_body', side_effect=conflict), patch('time.sleep') as sleep:
            with self.assertRaisesRegex(ValueError, 'Conflicting'): self.run_edit()
            sleep.assert_not_called()
        self.assertFalse((self.editorial_journal / 'result.json').exists())

    def test_changed_revision_files_and_unsafe_paths_are_rejected(self):
        (self.pages / 'body.md').write_text('unreviewed')
        with self.assertRaises(ValueError): self.run_edit()
        self.assertNotIn('edit', self.client.calls)
        for name in ('../body.md', '/tmp/body.md', 'https://example.com/body'):
            self.record['body']['path'] = name
            self.save_revision()
            with self.assertRaises(ValueError): load_revision(self.revision_path, self.revision_pin)

    def test_loader_enforces_client_bound_before_journal_or_network(self):
        with patch('release_page.MAX_JSON', len(self.body) - 1):
            with self.assertRaisesRegex(ValueError, 'client limit'): self.run_edit()
        self.assertFalse(self.editorial_journal.exists())
        self.assertNotIn('edit', self.client.calls)

    def test_revision_inputs_cannot_be_outputs(self):
        revision = load_revision(self.revision_path, self.revision_pin)
        for output in (self.pages, self.revision_path, self.pages / 'body.md'):
            with self.assertRaisesRegex(ValueError, 'overlap'): revision.separate_outputs(output)
        revision.separate_outputs(self.editorial_journal)

    def test_unjournalled_new_body_is_not_adopted(self):
        self.run_edit()
        self.editorial_journal = self.root / 'another-journal'
        with self.assertRaisesRegex(ValueError, 'predecessor'): self.run_edit()
        self.assertEqual(self.client.calls.count('edit'), 1)


if __name__ == '__main__':
    unittest.main()

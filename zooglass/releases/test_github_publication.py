"""Offline GitHub observations exercise durable mutation/reconciliation boundaries."""
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import github_publication as p


class GitHubFixture:
    def __init__(self):
        self.tag = None
        self.release = None
        self.assets = {}
        self.calls = []
        self.fail_before = None
        self.fail_after = None
        self.downloads = 0

    def get_tag(self, tag): return self.tag
    def find_release(self, tag): return deepcopy(self.release)
    def get_release(self, identifier): return deepcopy(self.release)

    def begin(self, operation):
        self.calls.append(operation)
        if self.fail_before == operation:
            self.fail_before = None
            raise TimeoutError('fixture request outcome unknown')

    def end(self, operation):
        if self.fail_after == operation:
            self.fail_after = None
            raise TimeoutError('fixture response lost')

    def create_tag(self, tag, commit):
        self.begin('tag')
        self.tag = commit
        self.end('tag')

    def create_draft(self, tag, commit, title, body):
        self.begin('draft')
        self.release = {'id': 42, 'tag_name': tag, 'target_commitish': commit,
                        'name': title, 'body': body, 'draft': True, 'prerelease': False}
        self.end('draft')
        return deepcopy(self.release)

    def list_assets(self, release_id):
        return [{'id': value['id'], 'name': name, 'state': 'uploaded', 'size': len(value['data']),
                 'download_count': self.downloads} for name, value in self.assets.items()]

    def upload_asset(self, release_id, name, data):
        operation = 'upload:' + name
        self.begin(operation)
        if name in self.assets: raise AssertionError('fixture forbids overwriting')
        self.assets[name] = {'id': len(self.assets) + 100, 'data': data}
        self.end(operation)

    def download_asset(self, identifier):
        self.downloads += 1
        return next(value['data'] for value in self.assets.values() if value['id'] == identifier)

    def publish_release(self, identifier):
        self.begin('publish')
        self.release['draft'] = False
        self.end('publish')
        return deepcopy(self.release)


class PublicationTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.assets = self.root / 'assets'; self.assets.mkdir()
        self.journal = self.root / 'journal'
        self.files = {'release-notes.md': b'# ZooGlass 0.1.4\nFixture only.\n',
                      'release-index.json': b'{"fixture":true}', 'service.zip': b'fixture-service'}
        for name, data in self.files.items(): (self.assets / name).write_bytes(data)
        self.manifest = {'format': 1, 'version': '0.1.4', 'sourceCommit': 'a' * 40,
                         'packageSha256': 'b' * 64,
                         'releaseNotesSha256': sha256(self.files['release-notes.md']).hexdigest(),
                         'files': {name: {'sha256': sha256(data).hexdigest(), 'size': len(data)}
                                   for name, data in self.files.items()}}
        self.pin = self.write_manifest()
        self.client = GitHubFixture()

    def write_manifest(self):
        raw = json.dumps(self.manifest).encode()
        (self.assets / 'manifest.json').write_bytes(raw)
        return sha256(raw).hexdigest()

    def publication(self):
        return p.GitHubPublication(self.assets, self.pin, self.journal, client=self.client)

    def test_draft_is_tag_bound_closed_and_reverified_without_new_writes(self):
        publisher = self.publication()
        receipt = publisher.prepare_draft()
        self.assertEqual(receipt['sourceCommit'], 'a' * 40)
        self.assertEqual(receipt['releaseId'], 42)
        self.assertIs(receipt['draft'], True)
        self.assertEqual(set(receipt['assets']), set(self.files))
        calls = self.client.calls.copy()
        self.assertEqual(publisher.prepare_draft(), receipt)
        self.assertEqual(publisher.verify_draft(), receipt)
        self.assertEqual(self.client.calls, calls)
        self.assertGreater(self.client.downloads, len(self.files))

    def test_new_draft_can_take_several_reads_to_appear(self):
        find = self.client.find_release
        reads = 0
        def delayed(tag):
            nonlocal reads
            reads += 1
            return None if reads <= 3 else find(tag)
        with patch.object(self.client, 'find_release', side_effect=delayed), patch('time.sleep') as sleep:
            self.assertEqual(self.publication().prepare_draft()['releaseId'], 42)
        self.assertEqual(sleep.call_count, 2)
        self.assertEqual(self.client.calls.count('draft'), 1)

    def test_unobserved_successful_draft_stops_at_bound_and_preserves_intent(self):
        with patch.object(self.client, 'find_release', return_value=None) as find, patch('time.sleep') as sleep:
            with self.assertRaisesRegex(ValueError, 'not visible'):
                self.publication().prepare_draft()
            self.assertEqual(find.call_count, 6)  # Initial lookup, then five observations.
            self.assertEqual(sleep.call_count, 4)
            with self.assertRaisesRegex(ValueError, 'Ambiguous'):
                self.publication().prepare_draft()
        self.assertEqual(self.client.calls.count('draft'), 1)
        self.assertTrue((self.journal / 'draft.intent.json').exists())
        self.assertFalse((self.journal / 'draft.result.json').exists())
        self.assertEqual(self.publication().prepare_draft()['releaseId'], 42)
        self.assertEqual(self.client.calls.count('draft'), 1)

    def test_new_draft_conflicting_metadata_is_not_polled_away(self):
        wrong = {'id': 42, 'tag_name': 'v0.1.4', 'name': 'Wrong title',
                 'body': 'wrong notes', 'draft': True, 'prerelease': False}
        with patch.object(self.client, 'find_release', side_effect=[None, wrong]) as find, patch('time.sleep') as sleep:
            with self.assertRaisesRegex(ValueError, 'metadata'):
                self.publication().prepare_draft()
        self.assertEqual(find.call_count, 2)
        sleep.assert_not_called()
        self.assertEqual(self.client.calls.count('draft'), 1)
        self.assertFalse((self.journal / 'draft.result.json').exists())

    def test_draft_observation_error_does_not_retry_or_repeat_mutation(self):
        with patch.object(self.client, 'find_release', side_effect=[None, TimeoutError('read failed')]) as find, patch('time.sleep') as sleep:
            with self.assertRaisesRegex(TimeoutError, 'read failed'):
                self.publication().prepare_draft()
        self.assertEqual(find.call_count, 2)
        sleep.assert_not_called()
        self.assertEqual(self.client.calls.count('draft'), 1)
        self.assertFalse((self.journal / 'draft.result.json').exists())

    def test_local_hash_inventory_name_and_size_are_checked_before_network(self):
        (self.assets / 'service.zip').write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError, 'bytes differ'): self.publication()
        self.assertEqual(self.client.calls, [])
        (self.assets / 'service.zip').write_bytes(self.files['service.zip'])
        (self.assets / 'extra').write_bytes(b'extra')
        with self.assertRaisesRegex(ValueError, 'inventory'): self.publication()
        (self.assets / 'extra').unlink()
        self.manifest['files']['service.zip']['size'] = True
        self.pin = self.write_manifest()
        with self.assertRaisesRegex(ValueError, 'size'): self.publication()

    def test_symlink_inputs_and_journal_overlap_are_rejected(self):
        original = self.assets / 'service.zip'
        original.unlink(); original.symlink_to(self.assets / 'release-notes.md')
        with self.assertRaises(ValueError): self.publication()
        original.unlink(); original.write_bytes(self.files['service.zip'])
        with self.assertRaisesRegex(ValueError, 'separate'):
            p.GitHubPublication(self.assets, self.pin, self.assets / 'journal', client=self.client)

    def test_conflicting_tag_or_release_never_gets_replaced(self):
        self.client.tag = 'c' * 40
        with self.assertRaisesRegex(ValueError, 'source'): self.publication().prepare_draft()
        self.assertEqual(self.client.calls, [])
        self.client.tag = 'a' * 40
        self.client.create_draft('v0.1.4', 'a' * 40, 'Wrong title', 'wrong notes')
        self.client.calls.clear()
        with self.assertRaisesRegex(ValueError, 'metadata'): self.publication().prepare_draft()
        self.assertEqual(self.client.calls, [])

    def test_ambiguous_tag_draft_and_asset_success_are_observed_not_repeated(self):
        for operation in ('tag', 'draft', 'upload:release-index.json'):
            with self.subTest(operation=operation):
                self.client = GitHubFixture()
                self.journal = self.root / operation.replace(':', '-')
                self.client.fail_after = operation
                with self.assertRaises(TimeoutError): self.publication().prepare_draft()
                self.publication().prepare_draft()
                self.assertEqual(self.client.calls.count(operation), 1)

    def test_ambiguous_absent_operation_is_never_blindly_retried(self):
        for operation in ('tag', 'draft', 'upload:release-index.json'):
            with self.subTest(operation=operation):
                self.client = GitHubFixture()
                self.journal = self.root / operation.replace(':', '-')
                self.client.fail_before = operation
                with self.assertRaises(TimeoutError): self.publication().prepare_draft()
                with self.assertRaisesRegex(ValueError, 'Ambiguous'): self.publication().prepare_draft()
                self.assertEqual(self.client.calls.count(operation), 1)

    def test_conflicting_existing_asset_stops_before_missing_asset_uploads(self):
        self.client.tag = 'a' * 40
        self.client.create_draft('v0.1.4', 'a' * 40, 'ZooGlass 0.1.4', self.files['release-notes.md'].decode())
        self.client.assets['service.zip'] = {'id': 99, 'data': b'wrong-service!!'}
        self.client.calls.clear()
        with self.assertRaisesRegex(ValueError, 'Remote asset'): self.publication().prepare_draft()
        self.assertEqual(self.client.calls, [])

    def test_unexpected_and_missing_previously_verified_assets_fail_closed(self):
        publisher = self.publication(); publisher.prepare_draft()
        calls = self.client.calls.copy()
        self.client.assets['extra'] = {'id': 999, 'data': b'extra'}
        with self.assertRaisesRegex(ValueError, 'Unexpected'): publisher.prepare_draft()
        del self.client.assets['extra']; del self.client.assets['service.zip']
        with self.assertRaisesRegex(ValueError, 'disappeared'): publisher.prepare_draft()
        self.assertEqual(self.client.calls, calls)

    def test_changed_remote_id_even_with_same_bytes_is_not_silently_adopted(self):
        publisher = self.publication(); publisher.prepare_draft()
        self.client.assets['service.zip']['id'] = 999
        with self.assertRaisesRegex(ValueError, 'observation conflicts'): publisher.verify_draft()

    def test_changed_package_and_torn_or_conflicting_intent_are_rejected(self):
        self.client.fail_before = 'tag'
        with self.assertRaises(TimeoutError): self.publication().prepare_draft()
        intent = self.journal / 'tag.intent.json'
        intent.write_text('{')
        with self.assertRaises(ValueError): self.publication().prepare_draft()
        intent.write_text(json.dumps({'tag': 'v0.1.5', 'sourceCommit': 'c' * 40}))
        with self.assertRaisesRegex(ValueError, 'intent differs'): self.publication().prepare_draft()
        self.manifest['packageSha256'] = 'd' * 64; self.pin = self.write_manifest()
        with self.assertRaisesRegex(ValueError, 'another release'): self.publication().prepare_draft()

    def test_fresh_verification_rejects_changed_recorded_prerequisite_intents(self):
        publisher = self.publication(); publisher.prepare_draft()
        for name in ('draft.intent.json', 'asset-service.zip.intent.json', 'draft.result.json'):
            path = self.journal / name
            original = path.read_bytes()
            changed = json.loads(original) | {'extra': 'not the recorded operation'}
            path.write_text(json.dumps(changed))
            with self.subTest(name=name), self.assertRaises(ValueError):
                publisher.verify_draft()
            path.write_bytes(original)

    def test_fsync_failure_happens_before_remote_mutation(self):
        with patch.object(p, 'sync_directory', side_effect=OSError('fixture fsync failed')):
            with self.assertRaises(OSError): self.publication().prepare_draft()
        self.assertEqual(self.client.calls, [])
        self.publication().prepare_draft()

    def test_publish_response_loss_reconciles_once_and_checks_current_assets(self):
        publisher = self.publication(); publisher.prepare_draft()
        self.client.fail_after = 'publish'
        with self.assertRaises(TimeoutError): publisher.publish()
        result = publisher.publish()
        self.assertIs(result['draft'], False)
        self.assertEqual(self.client.calls.count('publish'), 1)
        self.assertEqual(publisher.verify_published(), result)
        self.client.assets['service.zip']['data'] = b'changed'
        with self.assertRaisesRegex(ValueError, 'Remote asset'): publisher.publish()

    def test_unobserved_publish_does_not_repeat_and_publication_outside_journal_stops(self):
        publisher = self.publication(); publisher.prepare_draft()
        self.client.fail_before = 'publish'
        with self.assertRaises(TimeoutError): publisher.publish()
        with self.assertRaisesRegex(ValueError, 'Ambiguous'): publisher.publish()
        self.assertEqual(self.client.calls.count('publish'), 1)
        (self.journal / 'publish.intent.json').unlink()
        self.client.release['draft'] = False
        with self.assertRaisesRegex(ValueError, 'outside this journal'): publisher.publish()

    def test_tag_or_metadata_changed_during_download_is_rejected(self):
        publisher = self.publication(); publisher.prepare_draft()
        download = self.client.download_asset
        def changed(identifier):
            self.client.tag = 'c' * 40
            return download(identifier)
        self.client.download_asset = changed
        with self.assertRaisesRegex(ValueError, 'source'): publisher.verify_draft()


if __name__ == '__main__': unittest.main()

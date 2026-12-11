"""Credential-free transport fixtures for the fixed GitHub release API."""
import json
import os
import unittest
from unittest.mock import patch

from github_client import API, GitHubClient, GitHubError, MAX_JSON


def reply(value, code=200, headers=None):
    return code, headers or {}, json.dumps(value).encode()


class ClientTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {'ZOOGLASS_GITHUB_TOKEN': 'fixture_token'}))
        self.calls = []
        self.responses = []
        def transport(*args):
            self.calls.append(args)
            result = self.responses.pop(0)
            if isinstance(result, Exception): raise result
            return result
        self.client = GitHubClient(transport=transport)

    def test_draft_and_publication_always_explicitly_preserve_latest(self):
        self.responses = [reply({'login': 'sproates'}), reply({'id': 1}, 201),
                          reply({'login': 'sproates'}), reply({'id': 1})]
        self.client.create_draft('v0.1.4', 'a' * 40, 'ZooGlass 0.1.4', 'notes')
        self.client.publish_release(1)
        mutations = [call for call in self.calls if call[0] in ('POST', 'PATCH')]
        self.assertEqual(len(mutations), 2)
        for call in mutations:
            self.assertEqual(json.loads(call[3])['make_latest'], 'false')
            self.assertEqual(call[2]['X-GitHub-Api-Version'], '2026-03-10')
            self.assertEqual(call[2]['User-Agent'], 'ZooGlass-release')
        self.assertIs(json.loads(mutations[0][3])['draft'], True)
        self.assertIs(json.loads(mutations[1][3])['draft'], False)

    def test_editorial_update_changes_body_and_explicitly_preserves_tag(self):
        self.responses = [reply({'login': 'sproates'}), reply({'id': 42})]
        self.client.edit_release_body(42, 'v0.1.4', 'Reviewed guidance')
        self.assertEqual(self.calls[-1][0:2], ('PATCH', API + '/releases/42'))
        self.assertEqual(json.loads(self.calls[-1][3]), {'tag_name': 'v0.1.4', 'body': 'Reviewed guidance'})

    def test_editorial_update_refuses_wrong_account_and_invalid_body(self):
        self.responses = [reply({'login': 'other'})]
        with self.assertRaises(GitHubError): self.client.edit_release_body(42, 'v0.1.4', 'guidance')
        self.assertEqual([call[0] for call in self.calls], ['GET'])
        for body in ('', 'x' * (MAX_JSON + 1), None):
            with self.assertRaises(ValueError): self.client.edit_release_body(42, 'v0.1.4', body)
        self.assertEqual(len(self.calls), 1)

    def test_latest_is_read_publicly_and_promoted_only_by_explicit_command(self):
        self.responses = [reply({'id': 1, 'tag_name': 'embedded-v0.1.3'}),
                          reply({'login': 'sproates'}), reply({'id': 2})]
        self.assertEqual(self.client.get_latest()['id'], 1)
        self.assertNotIn('Authorization', self.calls[0][2])
        self.client.promote_latest(2)
        self.assertEqual(self.calls[-1][0:2], ('PATCH', API + '/releases/2'))
        self.assertEqual(json.loads(self.calls[-1][3]), {'make_latest': 'true'})

    def test_wrong_account_is_refused_before_mutation(self):
        self.responses = [reply({'login': 'other'})]
        with self.assertRaisesRegex(GitHubError, 'sproates'):
            self.client.create_tag('v0.1.4', 'a' * 40)
        self.assertEqual([c[0] for c in self.calls], ['GET'])

    def test_timeout_is_ambiguous_and_never_retried(self):
        self.responses = [reply({'login': 'sproates'}), TimeoutError('sensitive server detail')]
        with self.assertRaisesRegex(GitHubError, 'reconcile') as caught:
            self.client.create_tag('v0.1.4', 'a' * 40)
        self.assertNotIn('sensitive', str(caught.exception))
        self.assertEqual(len(self.calls), 2)

    def test_draft_listing_paginates_and_does_not_use_public_tag_lookup(self):
        self.responses = [reply([{'id': i, 'tag_name': 'other'} for i in range(100)]),
                          reply([{'id': 101, 'tag_name': 'v0.1.4', 'draft': True}])]
        self.assertEqual(self.client.find_release('v0.1.4')['id'], 101)
        self.assertTrue(self.calls[1][1].endswith('per_page=100&page=2'))

    def test_duplicate_releases_are_not_silently_adopted(self):
        self.responses = [reply([{'tag_name': 'v0.1.4'}, {'tag_name': 'v0.1.4'}])]
        with self.assertRaisesRegex(GitHubError, 'Conflicting'):
            self.client.find_release('v0.1.4')

    def test_annotated_tag_is_dereferenced_to_actual_commit(self):
        self.responses = [reply({'ref': 'refs/tags/v0.1.4', 'object': {'type': 'tag', 'sha': 'a' * 40}}),
                          reply({'sha': 'a' * 40, 'object': {'type': 'commit', 'sha': 'b' * 40}})]
        self.assertEqual(self.client.get_tag('v0.1.4'), 'b' * 40)
        self.assertEqual(self.calls[1][1], API + '/git/tags/' + 'a' * 40)

    def test_asset_redirect_drops_authorization_and_does_not_log_signed_url(self):
        self.responses = [(302, {'Location': 'https://release-assets.githubusercontent.com/asset?signature=fixture'}, b''),
                          (200, {}, b'asset')]
        self.assertEqual(self.client.download_asset(1), b'asset')
        self.assertIn('Authorization', self.calls[0][2])
        self.assertNotIn('Authorization', self.calls[1][2])
        self.assertEqual(self.calls[0][2]['Accept'], 'application/octet-stream')

    def test_untrusted_redirect_and_error_body_are_not_exposed(self):
        self.responses = [(302, {'location': 'https://attacker.invalid/secret'}, b'')]
        with self.assertRaisesRegex(GitHubError, 'redirect') as caught:
            self.client.download_asset(1)
        self.assertNotIn('secret', str(caught.exception))
        self.assertEqual(len(self.calls), 1)
        self.responses = [(403, {}, b'server secret')]
        with self.assertRaisesRegex(GitHubError, '403') as caught:
            self.client.get_release(1)
        self.assertNotIn('server secret', str(caught.exception))

    def test_public_download_metadata_and_tag_never_read_token(self):
        self.responses = [(200, {}, b'asset'), reply({'id': 2, 'draft': False}),
                          reply({'ref': 'refs/tags/v0.1.4', 'object': {'type': 'commit', 'sha': 'a' * 40}})]
        with patch.dict(os.environ, {'ZOOGLASS_GITHUB_TOKEN': '\ninvalid'}):
            self.assertEqual(self.client.download_public_asset('v0.1.4', 'service.zip'), b'asset')
            self.assertEqual(self.client.get_public_release('v0.1.4')['id'], 2)
            self.assertEqual(self.client.get_public_tag('v0.1.4'), 'a' * 40)
        self.assertTrue(all('Authorization' not in call[2] for call in self.calls))

    def test_public_asset_inventory_paginates_without_reading_credentials(self):
        self.responses = [reply([{'id': index, 'name': str(index)} for index in range(100)]),
                          reply([{'id': 101, 'name': 'last'}])]
        with patch.dict(os.environ, {'ZOOGLASS_GITHUB_TOKEN': '\ninvalid'}):
            self.assertEqual(len(self.client.list_public_assets(42)), 101)
        self.assertEqual(len(self.calls), 2)
        self.assertTrue(self.calls[1][1].endswith('/releases/42/assets?per_page=100&page=2'))
        self.assertTrue(all('Authorization' not in call[2] for call in self.calls))

    def test_invalid_inputs_and_oversize_responses_fail_closed(self):
        for value in ('../x', 'x?token=y', 'x\n', 'a/b'):
            with self.subTest(value=value), self.assertRaises(GitHubError):
                self.client.upload_asset(1, value, b'fixture')
        with self.assertRaises(GitHubError): self.client.get_release(True)
        self.assertEqual(self.calls, [])
        self.responses = [(200, {}, b'x' * (MAX_JSON + 1))]
        with self.assertRaisesRegex(GitHubError, 'size bound'): self.client.get_release(1)


if __name__ == '__main__': unittest.main()

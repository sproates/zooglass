"""Activation joins approved fixtures without publishing, rendering or executing Java."""
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import Mock, patch
from zipfile import ZipFile

import activation as a


class ActivationTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.assets, self.handoff = self.root / 'assets', self.root / 'handoff'
        self.assets.mkdir(); self.handoff.mkdir()
        self.package = self.root / 'package'; self.package.mkdir()
        self.source, self.renderer = 'a' * 40, 'b' * 40
        self.editions = []
        historical = a.historical_identity('0.1.3')
        self.add_edition(historical, 'c' * 40, 3)
        self.add_edition({'version': '0.1.4', 'sourceCommit': self.source, 'status': 'candidate',
                         'profiles': ['service', 'embedded'],
                         'artifacts': {'zooglass-embedded-0.1.4-javadoc.jar': {'sha256': 'd' * 64}}}, 'e' * 40, 9)
        self.handoff_pin = self.write(self.handoff / 'handoff.json', {'format': 1, 'purpose': 'documentation-preview',
            'catalogueSha256': 'f' * 64, 'requestSha256': 'a' * 64, 'editions': self.editions})
        target = self.editions[-1]
        self.index = {'documentation': {'bundleSha256': target['sha256'], 'guideSourceCommit': 'e' * 40,
            'documentationRevision': 9, 'handoffSha256': self.handoff_pin,
            'handoffAsset': 'zooglass-0.1.4-documentation-handoff.zip'}}
        index_pin = self.write(self.assets / 'release-index.json', self.index)
        notes_pin = self.write(self.assets / 'release-notes.md', '# ZooGlass 0.1.4\nFixture notes.')
        self.asset_manifest = {'releaseNotesSha256': notes_pin, 'version': '0.1.4', 'sourceCommit': self.source,
            'files': {name: {'sha256': pin, 'size': (self.assets / name).stat().st_size}
                      for name, pin in [('release-index.json', index_pin), ('release-notes.md', notes_pin)]}}
        self.assets_pin = 'c' * 64
        self.admitted = SimpleNamespace(package=self.package, package_sha256='d' * 64,
            input_paths=(self.package, self.handoff),
            summary={'documentation': {'handoffSha256': self.handoff_pin, 'bundleSha256': target['sha256']}})
        self.remote = Mock()
        self.remote.manifest = {'fixture': 'signed embedded bundle'}
        self.remote.status.return_value = {'deploymentState': 'PUBLISHED'}
        self.client = Mock()
        self.rows = [{'id': index, 'name': name, 'size': entry['size'], 'state': 'uploaded'}
                     for index, (name, entry) in enumerate(self.asset_manifest['files'].items(), 1)]
        self.client.get_public_tag.return_value = self.source
        self.client.list_public_assets.return_value = self.rows
        self.client.get_public_release.return_value = {'id': 7, 'tag_name': 'v0.1.4', 'name': 'ZooGlass 0.1.4',
            'body': (self.assets / 'release-notes.md').read_text(), 'draft': False, 'prerelease': False,
            'published_at': '2026-12-10T12:00:00Z'}
        self.github = Mock(); self.github.client = self.client
        self.github.verify_published.return_value = {'releaseId': 7,
            'assets': {row['name']: {'id': row['id'], **self.asset_manifest['files'][row['name']]} for row in self.rows}}
        self.service = {'releaseId': 7, 'assets': {row['name']: {'id': row['id'], 'size': row['size']} for row in self.rows}}
        self.central_report = self.root / 'central-report.json'
        self.central_pin = self.write(self.central_report, {'fixture': 'public Central report'})
        self.service_dir = self.root / 'service-evidence'; self.service_dir.mkdir()
        self.service_pin = self.write(self.service_dir / 'report.json', {'fixture': 'public service report'})
        self.request = self.root / 'request.json'; self.request_pin = self.write(self.request, {'fixture': 'admission'})
        self.review = {'format': 1, 'status': 'reviewed-for-activation', 'handoffSha256': self.handoff_pin,
            'rendererCommit': self.renderer,
            'editions': [{'version': entry['version'], 'bundleSha256': entry['sha256'],
                          'guideSourceCommit': entry['guideSourceCommit'], 'documentationRevision': entry['documentationRevision']}
                         for entry in self.editions],
            'readerQualification': {'path': 'reader.md', 'sha256': self.write(self.root / 'reader.md', 'Fixture full reader review')}}
        self.review_path = self.root / 'review.json'; self.review_pin = self.write(self.review_path, self.review)
        self.previous = {'websiteLatest': None, 'githubLatest': {'id': 4, 'tag': 'embedded-v0.1.3'}}
        self.output = self.root / 'activation.json'
        self.context = self.enterContext(patch.object(a, 'context', return_value=(self.admitted, self.remote, self.github)))
        self.enterContext(patch.object(a, 'handoff_path', return_value=self.handoff))
        self.assets_check = self.enterContext(patch.object(a, 'verify_assets', return_value=self.asset_manifest))
        self.central_check = self.enterContext(patch.object(a, 'verify_remote_report'))
        self.service_check = self.enterContext(patch.object(a, 'verify_service_report', return_value=self.service))

    def write(self, path, value):
        raw = value.encode() if isinstance(value, str) else a.encoded(value)
        path.write_bytes(raw)
        return sha256(raw).hexdigest()

    def add_edition(self, release, guide, revision):
        version = release['version']
        directory = self.handoff / 'editions' / version; directory.mkdir(parents=True)
        with ZipFile(directory / 'content.zip', 'w') as archive:
            archive.writestr('manifest.json', json.dumps({'release': release,
                'plan': {'guideSourceCommit': guide, 'documentationRevision': revision}}))
        self.editions.append({'version': version, 'bundle': f'editions/{version}/content.zip',
            'sha256': a.digest(directory / 'content.zip'), 'sourceCommit': release['sourceCommit'],
            'guideSourceCommit': guide, 'documentationRevision': revision,
            'javadocSha256': release['artifacts'][f'zooglass-embedded-{version}-javadoc.jar']['sha256'], 'sourceReferences': []})

    def prepare(self, **options):
        return a.prepare_activation(self.request, self.request_pin, self.assets, self.assets_pin,
            self.root / 'journal', self.central_report, self.central_pin, self.service_dir, self.service_pin,
            self.renderer, self.previous, self.output, handoff_review=self.review_path,
            handoff_review_pin=self.review_pin, github=self.client, central=self.remote, **options)

    def test_explicit_editorial_body_is_used_by_all_activation_observations(self):
        from release_page import PublishedBody
        body = PublishedBody('f' * 64, self.client.get_public_release.return_value['id'],
            'v0.1.4', self.source, self.assets_pin,
            self.asset_manifest['releaseNotesSha256'], 'Reviewed reader guidance')
        self.client.get_public_release.return_value['body'] = body.text
        self.prepare(body=body)
        self.github.verify_published.assert_called_with(body=body)
        self.client.get_public_release.return_value['body'] = 'Unexpected edit'
        with self.assertRaises(ValueError): self.prepare(body=body)

    def test_exact_handoff_and_review_are_retained_without_mutating_content(self):
        originals = {entry['bundle']: (self.handoff / entry['bundle']).read_bytes() for entry in self.editions}
        first = self.prepare()
        self.assertEqual(first, self.prepare())
        value = json.loads(self.output.read_text())
        self.assertEqual(value['documentation'], {'handoffSha256': self.handoff_pin,
            'reviewSha256': self.review_pin, 'editions': self.editions})
        self.assertEqual(value['publication']['publishedAt'], '2026-12-10T12:00:00Z')
        self.assertEqual(value['website']['rendererCommit'], self.renderer)
        self.assertNotIn('deploymentId', value)
        self.assertNotIn('latestComplete', value)
        self.assertTrue(all((self.handoff / name).read_bytes() == raw for name, raw in originals.items()))
        self.central_check.assert_called_with(self.central_report, self.central_pin, self.remote.manifest, None, 'published')

    def next_release(self):
        previous_pin = self.prepare()
        previous = self.root / 'previous-activation.json'
        self.output.rename(previous)
        old = deepcopy(self.editions[-1])
        self.add_edition({'version': '0.1.5', 'sourceCommit': 'f' * 40, 'status': 'candidate',
                         'profiles': ['service', 'embedded'],
                         'artifacts': {'zooglass-embedded-0.1.5-javadoc.jar': {'sha256': 'e' * 64}}}, 'a' * 40, 1)
        target = self.editions[-1]
        handoff = json.loads((self.handoff / 'handoff.json').read_text())
        handoff['editions'] = self.editions
        self.handoff_pin = self.write(self.handoff / 'handoff.json', handoff)
        self.admitted.summary['documentation'] = {'handoffSha256': self.handoff_pin, 'bundleSha256': target['sha256']}
        self.index['documentation'] = {'bundleSha256': target['sha256'], 'guideSourceCommit': 'a' * 40,
            'documentationRevision': 1, 'handoffSha256': self.handoff_pin,
            'handoffAsset': 'zooglass-0.1.5-documentation-handoff.zip'}
        self.asset_manifest.update(version='0.1.5', sourceCommit='f' * 40)
        for name, contents in [('release-index.json', self.index), ('release-notes.md', '# ZooGlass 0.1.5\nFixture notes.')]:
            item_pin = self.write(self.assets / name, contents)
            if name == 'release-notes.md': self.asset_manifest['releaseNotesSha256'] = item_pin
            self.asset_manifest['files'][name] = {'sha256': item_pin, 'size': (self.assets / name).stat().st_size}
        self.rows = [{'id': index, 'name': name, 'size': entry['size'], 'state': 'uploaded'}
                     for index, (name, entry) in enumerate(self.asset_manifest['files'].items(), 10)]
        self.client.list_public_assets.return_value = self.rows
        self.client.get_public_tag.return_value = 'f' * 40
        self.client.get_public_release.return_value.update(id=8, tag_name='v0.1.5', name='ZooGlass 0.1.5',
            body=(self.assets / 'release-notes.md').read_text())
        self.github.verify_published.return_value = {'releaseId': 8,
            'assets': {row['name']: {'id': row['id'], **self.asset_manifest['files'][row['name']]} for row in self.rows}}
        self.service.update(releaseId=8, assets={row['name']: {'id': row['id'], 'size': row['size']} for row in self.rows})
        self.review['handoffSha256'] = self.handoff_pin
        self.review['editions'] = [{'version': entry['version'], 'bundleSha256': entry['sha256'],
            'guideSourceCommit': entry['guideSourceCommit'], 'documentationRevision': entry['documentationRevision']}
            for entry in self.editions]
        self.review_pin = self.write(self.review_path, self.review)
        self.previous = {'websiteLatest': '0.1.4', 'githubLatest': {'id': 7, 'tag': 'v0.1.4'}}
        return previous, previous_pin, old

    def test_activation_cannot_add_a_file_to_verified_browser_evidence(self):
        previous, previous_pin, _ = self.next_release()
        self.admitted.summary['browser'] = {'package': '@zooglass/browser'}
        evidence = self.root / 'consumer'
        evidence.mkdir()
        self.output = evidence / 'activation.json'
        self.client.get_latest.return_value = {'id': 7, 'tag_name': 'v0.1.4', 'draft': False, 'prerelease': False}
        with patch('public_browser.verify_report', return_value={'releaseId': 8}), \
                patch('browser_publication.BrowserRelease.load'), \
                patch('site_evidence.download', return_value=b'{"latestComplete":"0.1.4"}'), \
                self.assertRaisesRegex(ValueError, 'separate'):
            self.prepare(previous_activation=previous, previous_activation_pin=previous_pin,
                         public_browser=(evidence, 'a'*64))
        self.assertEqual(list(evidence.iterdir()), [])

    def test_browser_activation_requires_public_consumer_and_previous_live_pointers(self):
        previous, previous_pin, _ = self.next_release()
        self.admitted.summary['browser'] = {'package': '@zooglass/browser'}
        options = dict(previous_activation=previous, previous_activation_pin=previous_pin)
        with self.assertRaisesRegex(ValueError, 'Missing public browser'):
            self.prepare(**options)
        self.client.get_latest.return_value = {'id': 7, 'tag_name': 'v0.1.4', 'draft': False, 'prerelease': False}
        with patch('public_browser.verify_report', return_value={'releaseId': 8}), \
                patch('browser_publication.BrowserRelease.load') as load, patch('site_evidence.download') as site:
            site.return_value = b'{"latestComplete":"0.1.3"}'
            with self.assertRaisesRegex(ValueError, 'Previous release'):
                self.prepare(**options, public_browser=(self.root / 'consumer', 'a'*64))
            self.assertFalse(self.output.exists())
            site.return_value = b'{"latestComplete":"0.1.4"}'
            self.prepare(**options, public_browser=(self.root / 'consumer', 'a'*64))
            load.return_value.confirm.assert_called_with(self.central_pin, 8)

    def test_next_release_retains_prior_combined_identity_and_exact_docs(self):
        previous, previous_pin, old = self.next_release()
        self.prepare(previous_activation=previous, previous_activation_pin=previous_pin)
        value = json.loads(self.output.read_text())
        self.assertEqual(value['previousActivationSha256'], previous_pin)
        self.assertEqual(set(value['retainedPublications']), {'0.1.4'})
        retained = value['retainedPublications']['0.1.4']
        self.assertEqual(retained['edition'], old)
        self.assertEqual(retained['activationSha256'], previous_pin)
        self.assertEqual(retained['publication']['tag'], 'v0.1.4')
        self.assertEqual(value['publication']['tag'], 'v0.1.5')
        self.assertNotIn('retainedPublications', retained)

    def test_retained_combined_edition_cannot_be_missing_or_silently_revised(self):
        previous, previous_pin, _ = self.next_release()
        retained, _ = a.previous_publications(previous, previous_pin, '0.1.5')
        manifest = json.loads((self.handoff / 'handoff.json').read_text())
        manifest['editions'] = [entry for entry in self.editions if entry['version'] != '0.1.4']
        missing_pin = self.write(self.handoff / 'handoff.json', manifest)
        with self.assertRaisesRegex(ValueError, 'cannot be dropped'):
            a.editions_from_handoff(self.handoff, missing_pin, '0.1.5', 'f' * 40, self.editions[-1]['sha256'], retained)
        original = retained['0.1.4']['edition']
        retained['0.1.4']['edition'] = original | {'documentationRevision': original['documentationRevision'] + 1}
        manifest['editions'] = self.editions
        changed_pin = self.write(self.handoff / 'handoff.json', manifest)
        with self.assertRaisesRegex(ValueError, 'documentation changed'):
            a.editions_from_handoff(self.handoff, changed_pin, '0.1.5', 'f' * 40, self.editions[-1]['sha256'], retained)

    def test_previous_activation_requires_its_pin_and_a_strictly_earlier_target(self):
        previous, previous_pin, _ = self.next_release()
        with self.assertRaisesRegex(ValueError, 'pin'):
            a.previous_publications(previous, '0' * 64, '0.1.5')
        with self.assertRaisesRegex(ValueError, 'precede'):
            a.previous_publications(previous, previous_pin, '0.1.4')
        value = json.loads(previous.read_text())
        value['retainedPublications'] = {'0.1.2': {}}
        invalid_pin = self.write(previous, value)
        with self.assertRaises(ValueError): a.previous_publications(previous, invalid_pin, '0.1.5')

    def test_actual_report_and_admission_failures_do_not_create_activation(self):
        for verifier in (self.context, self.assets_check, self.central_check, self.service_check, self.github.verify_published):
            verifier.side_effect = ValueError('fixture rejected')
            with self.subTest(verifier=verifier), self.assertRaisesRegex(ValueError, 'fixture rejected'):
                self.prepare()
            self.assertFalse(self.output.exists()); verifier.side_effect = None

    def test_central_must_be_published_and_fresh_github_must_match_service_report(self):
        self.remote.status.return_value = {'deploymentState': 'PUBLISHING'}
        with self.assertRaisesRegex(ValueError, 'Central'): self.prepare()
        self.remote.status.return_value = {'deploymentState': 'PUBLISHED'}
        self.github.verify_published.return_value['releaseId'] = 8
        with self.assertRaisesRegex(ValueError, 'qualified public service'): self.prepare()
        self.assertFalse(self.output.exists())

    def test_unauthed_public_metadata_and_publication_date_are_checked(self):
        self.client.list_public_assets.return_value = []
        with self.assertRaisesRegex(ValueError, 'inventory'): self.prepare()
        self.client.list_public_assets.return_value = self.rows
        for date in (None, '2026-13-10T12:00:00Z', '2026-12-10', '2026-12-10T12:00:00Z\n'):
            self.client.get_public_release.return_value['published_at'] = date
            with self.subTest(date=date), self.assertRaises(ValueError): self.prepare()

    def test_full_handoff_review_cannot_cover_only_target_or_another_renderer(self):
        for field, value in (('editions', self.review['editions'][-1:]), ('rendererCommit', 'f' * 40),
                             ('handoffSha256', '0' * 64), ('status', 'preview-verified')):
            changed = self.review | {field: value}
            self.review_pin = self.write(self.review_path, changed)
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, 'review differs'): self.prepare()

    def test_altered_historical_identity_is_not_relabelled_as_published(self):
        wrong = a.historical_identity('0.1.3') | {'profiles': ['service', 'embedded']}
        with patch.object(a, 'historical_identity', return_value=wrong):
            with self.assertRaisesRegex(ValueError, 'Historical documentation'): self.prepare()

    def test_another_combined_edition_and_duplicate_versions_are_rejected(self):
        entry = self.editions[-1]
        original = (self.handoff / 'handoff.json').read_bytes()
        for extra in (entry, entry | {'version': '0.1.5'}):
            manifest = json.loads(original); manifest['editions'].append(extra)
            new_pin = self.write(self.handoff / 'handoff.json', manifest)
            with self.subTest(extra=extra['version']), self.assertRaises(ValueError):
                a.editions_from_handoff(self.handoff, new_pin, '0.1.4', self.source, entry['sha256'])

    def test_newer_previous_state_and_output_overlap_are_refused(self):
        self.previous['websiteLatest'] = '0.1.5'
        with self.assertRaisesRegex(ValueError, 'newer'): self.prepare()
        self.previous['websiteLatest'] = None
        self.previous['githubLatest']['tag'] = 'legacy-release'
        a.check_previous(self.previous, '0.1.4', {'0.1.3', '0.1.4'})
        self.output = self.handoff / 'activation.json'
        with self.assertRaisesRegex(ValueError, 'separate'): self.prepare()

    def test_index_must_include_exact_original_handoff_and_output_is_immutable(self):
        changed = deepcopy(self.index); changed['documentation']['handoffSha256'] = '0' * 64
        changed_pin = self.write(self.assets / 'release-index.json', changed)
        self.asset_manifest['files']['release-index.json']['sha256'] = changed_pin
        with self.assertRaisesRegex(ValueError, 'complete handoff'): self.prepare()
        index_pin = self.write(self.assets / 'release-index.json', self.index)
        self.asset_manifest['files']['release-index.json']['sha256'] = index_pin
        self.asset_manifest['files']['release-index.json']['size'] = (self.assets / 'release-index.json').stat().st_size
        self.prepare(); self.output.write_text('{}')
        with self.assertRaisesRegex(ValueError, 'conflicts'): self.prepare()


if __name__ == '__main__': unittest.main()

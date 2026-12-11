"""Public download and execution gates using fixture assets and a fake public client."""
from copy import deepcopy
import json
import os
from pathlib import Path
import subprocess
from types import SimpleNamespace
from unittest.mock import Mock, patch
import unittest

import test_release_assets as fixtures
import public_service as public
from qualification import CHECKS


class PublicServiceTests(unittest.TestCase):
    prepare = fixtures.AssetTests.prepare
    def setUp(self):
        fixtures.AssetTests.setUp(self)
        self.assets_pin = self.prepare()
        self.evidence = self.root / 'public-evidence'
        self.github = Mock()
        self.github.get_public_tag.return_value = 'a' * 40
        self.github.get_public_release.return_value = {'id': 7, 'tag_name': 'v0.1.4', 'draft': False,
            'prerelease': False, 'name': 'ZooGlass 0.1.4',
            'body': (self.output / 'release-notes.md').read_text()}
        manifest = json.loads((self.output / 'manifest.json').read_text())
        self.asset_rows = [{'id': index, 'name': name, 'state': 'uploaded', 'size': entry['size']}
                           for index, (name, entry) in enumerate(manifest['files'].items(), 1)]
        self.github.list_public_assets.return_value = self.asset_rows
        self.github.download_public_asset.side_effect = lambda tag, name: (self.output / name).read_bytes()
        self.smoke = self.enterContext(patch.object(public, 'smoke', return_value=[{'name': n, 'status': 'passed'} for n in CHECKS]))

    def verify(self, **options):
        return public.verify_public_service(self.admitted, self.handoff, self.output, self.assets_pin,
                                            self.evidence, github=self.github, **options)

    def test_explicit_editorial_body_is_checked_before_and_after_smoke(self):
        from release_page import PublishedBody
        manifest = json.loads((self.output / 'manifest.json').read_text())
        body = PublishedBody('f' * 64, 7, 'v0.1.4', 'a' * 40, self.assets_pin,
                             manifest['releaseNotesSha256'], 'Reviewed guidance')
        self.github.get_public_release.return_value['body'] = body.text
        self.assertEqual(self.verify(body=body)['status'], 'passed')
        self.evidence = self.root / 'changed-page-evidence'
        original = deepcopy(self.github.get_public_release.return_value)
        self.github.get_public_release.side_effect = [original, original | {'body': 'Unexpected edit'}]
        with self.assertRaisesRegex(ValueError, 'identity differs'): self.verify(body=body)
        self.assertEqual(json.loads((self.evidence / 'report.json').read_text())['status'], 'failed')

    def test_verified_public_bytes_are_extracted_before_service_execution(self):
        report = self.verify()
        self.assertEqual(report['status'], 'passed')
        self.assertFalse(report['releaseReady'])
        self.assertEqual(report['checks'], [{'name': n, 'status': 'passed'} for n in CHECKS])
        self.assertEqual((self.evidence / 'package/manifest.json').read_bytes(), b'outer fixture')
        self.smoke.assert_called_once()
        self.assertIn('downloads/release-index.json', report['files'])

    def test_changed_download_never_executes(self):
        self.github.download_public_asset.side_effect = lambda tag, name: b'truncated'
        with self.assertRaisesRegex(ValueError, 'asset differs'):
            self.verify()
        self.smoke.assert_not_called()
        self.assertEqual(json.loads((self.evidence / 'report.json').read_text())['status'], 'failed')

    def test_draft_or_wrong_tag_is_not_public_evidence(self):
        self.github.get_public_release.return_value['draft'] = True
        with self.assertRaisesRegex(ValueError, 'identity differs'):
            self.verify()
        self.github.download_public_asset.assert_not_called()
        self.smoke.assert_not_called()

    def test_failed_smoke_keeps_failed_evidence_and_cannot_be_success(self):
        self.smoke.side_effect = RuntimeError('fixture smoke failure')
        with self.assertRaisesRegex(RuntimeError, 'fixture smoke failure'):
            self.verify()
        report = json.loads((self.evidence / 'report.json').read_text())
        self.assertEqual(report['failure'], {'phase': 'signed-service-checks', 'kind': 'RuntimeError'})
        self.assertEqual(report['status'], 'failed')

    def test_title_and_closed_asset_inventory_are_checked_before_downloads(self):
        for mutation in ('title', 'extra', 'missing', 'duplicate-name', 'duplicate-id', 'size', 'state'):
            with self.subTest(mutation=mutation):
                self.evidence = self.root / ('evidence-' + mutation)
                self.github.get_public_release.return_value['name'] = 'ZooGlass 0.1.4'
                rows = deepcopy(self.asset_rows)
                if mutation == 'title':
                    self.github.get_public_release.return_value['name'] = 'Unreviewed release'
                elif mutation == 'extra':
                    rows.append({'id': 999, 'name': 'unexpected.jar', 'state': 'uploaded', 'size': 1})
                elif mutation == 'missing':
                    rows.pop()
                elif mutation == 'duplicate-name':
                    rows[1]['name'] = rows[0]['name']
                elif mutation == 'duplicate-id':
                    rows[1]['id'] = rows[0]['id']
                elif mutation == 'size':
                    rows[0]['size'] += 1
                else:
                    rows[0]['state'] = 'starter'
                self.github.list_public_assets.return_value = rows
                with self.assertRaisesRegex(ValueError, 'Public GitHub'):
                    self.verify()
                self.github.download_public_asset.assert_not_called()
                self.smoke.assert_not_called()

    def test_same_bytes_with_replaced_asset_id_cannot_pass_final_observation(self):
        changed = deepcopy(self.asset_rows)
        changed[0]['id'] = 999
        self.github.list_public_assets.side_effect = [self.asset_rows, changed]
        with self.assertRaisesRegex(ValueError, 'changed during verification'):
            self.verify()
        self.smoke.assert_called_once()
        report = json.loads((self.evidence / 'report.json').read_text())
        self.assertEqual(report['status'], 'failed')

    def test_download_counts_do_not_change_asset_identity(self):
        counted = [dict(row, download_count=17) for row in self.asset_rows]
        self.github.list_public_assets.side_effect = [self.asset_rows, counted]
        self.assertEqual(self.verify()['status'], 'passed')


class SmokeBoundaryTests(unittest.TestCase):
    def test_ha_selector_is_removed_only_from_standalone_child_on_success_and_failure(self):
        admitted = SimpleNamespace(package_sha256='a' * 64, keyring=Path('/fixture/public.asc'),
                                   fingerprint='B' * 40)
        checks = [{'name': name, 'status': 'passed'} for name in CHECKS]
        for selector in (None, '/fixture/ha-agent'):
            for failed in (False, True):
                with self.subTest(selector=selector, failed=failed), patch.dict(os.environ, {}, clear=True):
                    os.environ['ZOOGLASS_RELEASE_JAR'] = '/fixture/service.jar'
                    os.environ['ZOOGLASS_RELEASE_JAR_SHA256'] = 'c' * 64
                    if selector is not None:
                        os.environ['ZOOGLASS_HA_FAULT_AGENT_DIRECTORY'] = selector
                    before = dict(os.environ)
                    with patch.object(public.subprocess, 'run',
                            return_value=subprocess.CompletedProcess([], 0, json.dumps(checks))) as run:
                        if failed:
                            run.side_effect = subprocess.CalledProcessError(1, ['fixture-worker'])
                            with self.assertRaises(subprocess.CalledProcessError):
                                public.smoke(Path('/fixture/package'), admitted, Path('/fixture/logs'))
                        else:
                            self.assertEqual(public.smoke(Path('/fixture/package'), admitted, Path('/fixture/logs')), checks)
                        child = run.call_args.kwargs['env']
                        self.assertNotIn('ZOOGLASS_HA_FAULT_AGENT_DIRECTORY', child)
                        self.assertEqual(child['ZOOGLASS_RELEASE_JAR'], '/fixture/service.jar')
                        self.assertEqual(child['ZOOGLASS_RELEASE_JAR_SHA256'], 'c' * 64)
                        self.assertEqual(dict(os.environ), before)

    def test_exact_package_and_complete_checks_cross_credential_free_boundary(self):
        admitted = SimpleNamespace(package_sha256='a' * 64, keyring=Path('/fixture/public.asc'),
                                   fingerprint='B' * 40)
        checks = [{'name': name, 'status': 'passed'} for name in CHECKS]
        tokens = {'ZOOGLASS_CENTRAL_TOKEN': 'fixture_central', 'ZOOGLASS_GITHUB_TOKEN': 'fixture_github'}
        with patch.dict(os.environ, tokens), patch.object(public.subprocess, 'run',
                return_value=subprocess.CompletedProcess([], 0, json.dumps(checks))) as run:
            self.assertEqual(public.smoke(Path('/fixture/package'), admitted, Path('/fixture/logs')), checks)
            command = run.call_args.args[0]
            self.assertEqual(command[:4], [public.sys.executable, '-I', '-c', public.SMOKE])
            self.assertEqual(command[4:], [str(Path(public.__file__).parent), '/fixture/package',
                'a' * 64, '/fixture/public.asc', 'B' * 40, '/fixture/logs'])
            self.assertTrue(run.call_args.kwargs['check'])
            self.assertEqual(run.call_args.kwargs['timeout'], 600)
            for name, value in tokens.items():
                self.assertNotIn(name, run.call_args.kwargs['env'])
                self.assertEqual(os.environ[name], value)
            for invalid in (checks[:-1], [dict(row, status='failed') for row in checks]):
                run.return_value.stdout = json.dumps(invalid)
                with self.assertRaisesRegex(ValueError, 'Incomplete public service checks'):
                    public.smoke(Path('/fixture/package'), admitted, Path('/fixture/logs'))
            run.side_effect = subprocess.CalledProcessError(1, ['fixture-worker'])
            with self.assertRaises(subprocess.CalledProcessError):
                public.smoke(Path('/fixture/package'), admitted, Path('/fixture/logs'))


if __name__ == '__main__':
    unittest.main()

"""Admission joins real verifier results; fixtures never qualify a real release."""
from copy import deepcopy
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

import admission as a
import browser_admission as browser
from compatibility_manifest import inventory


class AdmissionFixture(unittest.TestCase):
    def prepare(self, version):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        for name in ('package/embedded/evidence', 'candidate/combined', 'prepared', 'operational',
                     'examples', 'ha', f'handoff/editions/{version}', 'website', 'preview'):
            (self.root / name).mkdir(parents=True)
        self.commit, self.pin = 'a' * 40, 'b' * 64
        self.payload = {f'zooglass-embedded-{version}{suffix}': str(index) * 64 for index, suffix in
                        enumerate(('.jar', '.pom', '-sources.jar', '-javadoc.jar'), 1)}
        self.combined = {'embeddedPayload': self.payload, 'embeddedManifestSha256': 'c' * 64}
        self.write('candidate/combined/manifest.json', self.combined)
        self.write('package/combined-candidate.json', self.combined)
        self.bound = {'version': version, 'sourceCommit': self.commit, 'serviceSha256': 'd' * 64,
                      'combinedManifestSha256': self.pin,
                      'distributionFiles': {name: self.pin for name in a.signed_package.service_files(version)}}
        self.signed = {'version': version, 'sourceCommit': self.commit,
                       'embeddedManifestSha256': 'e' * 64,
                       'files': {'service/' + name: pin for name, pin in self.bound['distributionFiles'].items()}}
        self.edition = {'version': version, 'bundle': f'editions/{version}/content.zip', 'sha256': self.pin,
                        'guideSourceCommit': 'f' * 40, 'documentationRevision': 9}
        self.content = {'release': {'sourceCommit': self.commit, 'status': 'candidate',
                                   'profiles': ['service', 'embedded'],
                                   'artifacts': {name: {'sha256': pin} for name, pin in
                                                 (self.payload | {f'zooglass-{version}.jar': 'd' * 64}).items()},
                                   'evidence': {'combined.json': {'sha256': self.pin},
                                                'candidate.json': {'sha256': 'c' * 64}}}}
        self.bundle()
        handoff_pin = self.write('handoff/handoff.json', {'editions': [self.edition]})
        notes_pin = self.write('notes.md', f'# ZooGlass {version}\nCandidate notes.\n')
        self.write('package/embedded/evidence/release-notes.md', f'# ZooGlass {version}\nCandidate notes.\n')
        reader_pin = self.write('reader.md', 'Fixture technical reader review, not actual evidence.')
        self.review = {'format': 1, 'status': 'reviewed-for-staging', 'releaseReady': False,
                       'version': version, 'sourceCommit': self.commit, 'bundleSha256': self.edition['sha256'],
                       'guideSourceCommit': 'f' * 40, 'documentationRevision': 9,
                       'releaseNotesSha256': notes_pin,
                       'readerQualification': {'path': 'reader.md', 'sha256': reader_pin}}
        self.write('keyring', 'fixture public key')
        review_pin = self.write('qualification.json', self.review)
        self.request = {'format': 1, 'package': {'path': 'package', 'sha256': self.pin,
                                                'keyring': 'keyring', 'fingerprint': 'A' * 40},
                        'candidate': 'candidate', 'prepared': {'path': 'prepared', 'sha256': self.pin},
                        'reports': {name: {'path': name, 'sha256': self.pin} for name in ('operational', 'examples', 'ha')},
                        'documentation': {'handoff': {'path': 'handoff', 'sha256': handoff_pin},
                                          'website': {'checkout': 'website', 'commit': self.commit,
                                                      'preview': 'preview', 'receiptSha256': self.pin}},
                        'releaseNotes': {'path': 'notes.md', 'sha256': notes_pin},
                        'qualification': {'path': 'qualification.json', 'sha256': review_pin}}
        self.package_check = self.enterContext(patch.object(a.signed_package, 'verify_package', return_value=self.signed))
        self.enterContext(patch.object(a, 'candidate_identity', return_value=self.bound))
        self.checkout = self.enterContext(patch.object(a, 'clean_checkout'))
        self.reports = self.enterContext(patch.object(a, 'verify_reports', return_value={name: self.bound for name in ('operational', 'examples', 'ha')}))
        self.website = self.enterContext(patch.object(a, 'verify_website'))

    def write(self, name, value):
        raw = value.encode() if isinstance(value, str) else (json.dumps(value) + '\n').encode()
        (self.root / name).write_bytes(raw)
        return sha256(raw).hexdigest()

    def bundle(self):
        with ZipFile(self.root / 'handoff' / self.edition['bundle'], 'w') as archive:
            archive.writestr('manifest.json', json.dumps(self.content))
        self.edition['sha256'] = a.digest(self.root / 'handoff' / self.edition['bundle'])
        if hasattr(self, 'request'):
            self.request['documentation']['handoff']['sha256'] = self.write(
                'handoff/handoff.json', {'editions': [self.edition]})

    def inspect(self):
        pin = self.write('request.json', self.request)
        return a.inspect_admission(self.root / 'request.json', pin)


class BrowserFixture(AdmissionFixture):
    def setUp(self):
        # Synthetic future version and simulated upstream verifiers.
        self.prepare('0.1.5')
        (self.root / 'browser/downloads').mkdir(parents=True)
        files = {}
        for ext in ('zip', 'tgz'):
            name = f'zooglass-browser-0.1.5.{ext}'
            files[name] = {'sha256': self.write('browser/downloads/' + name, ext), 'bytes': len(ext)}
        (self.root / 'package/service').mkdir()
        service = 'zooglass-0.1.5.jar'
        service_pin = self.write('package/service/' + service, 'jar')
        self.bound['serviceSha256'] = self.bound['distributionFiles'][service] = service_pin
        self.signed['files']['service/' + service] = service_pin
        self.signed['files']['combined-candidate.json'] = self.pin
        self.content['release']['artifacts'][service]['sha256'] = service_pin
        self.content['release']['artifacts'].update(files)
        self.bundle()
        self.review['bundleSha256'] = self.edition['sha256']
        self.request['qualification']['sha256'] = self.write('qualification.json', self.review)
        self.signature_pin = self.write('browser/manifest.json.asc', 'signature')
        self.results = self.root / 'results'
        self.results.mkdir()
        identity = {'version': '0.1.5', 'sourceCommit': self.commit, 'serviceSha256': service_pin,
                    'signedPackageSha256': self.pin, 'purpose': 'browser-release-candidate'}
        self.transfer = {**identity, 'primaryFingerprint': 'A' * 40, 'combinedManifestSha256': self.pin,
                         'files': files, 'package': '@zooglass/browser'}
        self.transfer['keySha256'] = self.write('package/embedded/evidence/public-key.asc', 'fixture public key')
        self.manifest_pin = self.write('browser/manifest.json', self.transfer)
        self.request.update(format=2, browser={
            'candidate': {'path': 'browser', 'sha256': self.manifest_pin},
            'qualification': {'path': 'results', 'sha256': self.pin}})
        self.browser_check = self.enterContext(patch.object(browser, 'verify', return_value=self.transfer))
        for service in ('candidate', 'published'):
            for case, title in browser.CASES.items():
                self.write(f'results/{service}-{case}.tap',
                           f'TAP version 13\nok 1 - chromium: {title}\nok 2 - firefox: {title}\n'
                           f'ok 3 - webkit: {title}\n1..3\n# tests 3\n# pass 3\n# fail 0\n'
                           '# cancelled 0\n# skipped 0\n# todo 0\n')
        self.report = {**identity, 'format': 1, 'releaseReady': False, 'browserManifestSha256': self.manifest_pin,
                       'previous': deepcopy(browser.previous_service(identity['version'])), 'engines': ['chromium', 'firefox', 'webkit'],
                       'checks': list(browser.CASES)}
        self.repin_results()

    def repin_results(self):
        self.report['logs'] = inventory(self.results, {'report.json'})
        self.request['browser']['qualification']['sha256'] = self.write('results/report.json', self.report)


class BrowserAdmissionTests(BrowserFixture):
    def test_browser_service_is_pinned_by_candidate_version(self):
        self.assertEqual(browser.previous_service('0.1.5')['version'], '0.1.4')
        previous = browser.previous_service('0.1.6')
        self.assertEqual(previous['version'], '0.1.5')
        self.assertEqual(previous['sourceCommit'], 'd5ddb28b5f36595397abab177a6ec1128ec380dc')
        with self.assertRaises(ValueError):
            browser.previous_service('0.1.7')
        self.report['previous'] = previous
        self.repin_results()
        with self.assertRaisesRegex(ValueError, 'Browser report differs'):
            self.inspect()

    def test_browser_admission_binds_both_downloads_and_rechecks_the_transfer(self):
        result = self.inspect()
        self.assertEqual(result.browser_directory, self.root / 'browser')
        self.assertEqual(result.summary['browser']['signatureSha256'], self.signature_pin)
        self.assertEqual(result.summary['browser']['files'], self.transfer['files'])
        self.assertIn('npm-publication', result.summary['pending'])
        self.assertIn(self.results, result.input_paths)
        self.assertEqual(self.browser_check.call_count, 2)
        self.browser_check.assert_called_with(self.root / 'browser', self.manifest_pin, purpose='browser-release-candidate')
        self.browser_check.side_effect = [self.transfer, dict(self.transfer, primaryFingerprint='C' * 40)]
        with self.assertRaisesRegex(ValueError, 'another signer'):
            self.inspect()

    def test_future_release_cannot_downgrade_or_omit_browser_inputs(self):
        del self.request['browser']
        for fmt in (1, 2):
            self.request['format'] = fmt
            with self.assertRaises(ValueError):
                self.inspect()

    def test_browser_artifacts_must_be_in_documentation(self):
        del self.content['release']['artifacts']['zooglass-browser-0.1.5.zip']
        self.bundle()
        with self.assertRaisesRegex(ValueError, 'Documentation artifacts'):
            self.inspect()

    def test_rehashed_browser_results_still_need_all_named_engine_passes(self):
        log = self.results / 'published-browser-viewer-protected.tap'
        log.write_text(log.read_text().replace('webkit', 'firefox'))
        with self.assertRaisesRegex(ValueError, 'Browser report'):
            self.inspect()
        self.repin_results()
        with self.assertRaisesRegex(ValueError, 'TAP results'):
            self.inspect()
        log.unlink()
        self.repin_results()
        with self.assertRaisesRegex(ValueError, 'Incomplete'):
            self.inspect()

    def test_wrong_package_and_predecessor_are_rejected(self):
        for field in ('signedPackageSha256', 'combinedManifestSha256', 'serviceSha256', 'sourceCommit', 'version'):
            with self.subTest(field=field), patch.dict(self.transfer, {field: 'wrong'}):
                with self.assertRaisesRegex(ValueError, 'another signer'):
                    self.inspect()
        self.report['previous']['serviceSha256'] = self.pin
        self.repin_results()
        with self.assertRaisesRegex(ValueError, 'Browser report'):
            self.inspect()


class AdmissionTests(AdmissionFixture):
    def setUp(self):
        self.prepare('0.1.4')

    def test_complete_join_only_admits_staging_and_retains_all_inputs(self):
        value = self.inspect()
        self.assertEqual(value.summary['status'], 'admitted-for-staging')
        self.assertIs(value.summary['releaseReady'], False)
        self.assertIn('github-draft', value.summary['pending'])
        self.assertIn('documentation-activation', value.summary['pending'])
        self.assertIn(self.root / 'reader.md', value.input_paths)
        self.assertIn(self.root / 'website', value.input_paths)
        self.reports.assert_called_once()
        self.website.assert_called_once()
        self.assertEqual(value.embedded_manifest_sha256, 'e' * 64)

    def test_verifier_failures_are_not_replaced_with_status_only_checks(self):
        for verifier in (self.package_check, self.reports, self.website, self.checkout):
            with self.subTest(verifier=verifier):
                verifier.side_effect = ValueError('retained evidence changed')
                with self.assertRaisesRegex(ValueError, 'retained evidence changed'):
                    self.inspect()
                verifier.side_effect = None

    def test_package_revalidated_after_slow_checks(self):
        self.package_check.side_effect = [self.signed, self.signed | {'version': '0.1.5'}]
        with self.assertRaisesRegex(ValueError, 'changed during admission'):
            self.inspect()

    def test_other_candidate_or_distribution_is_rejected(self):
        self.write('package/combined-candidate.json', {'different': True})
        with self.assertRaisesRegex(ValueError, 'candidate differ'):
            self.inspect()
        self.write('package/combined-candidate.json', self.combined)
        self.bound['distributionFiles']['zooglass-0.1.4-service.zip'] = '0' * 64
        with self.assertRaisesRegex(ValueError, 'distributions differ'):
            self.inspect()

    def test_report_for_another_service_is_rejected(self):
        other = deepcopy(self.bound)
        other['serviceSha256'] = '0' * 64
        self.reports.return_value = {'operational': self.bound, 'examples': self.bound, 'ha': other}
        with self.assertRaisesRegex(ValueError, 'different candidate'):
            self.inspect()

    def test_documentation_source_artifact_and_candidate_pins_are_joined(self):
        original = deepcopy(self.content)
        for kind in ('source', 'artifact', 'candidate'):
            self.content = deepcopy(original)
            release = self.content['release']
            if kind == 'source': release['sourceCommit'] = '0' * 40
            elif kind == 'artifact': release['artifacts']['zooglass-0.1.4.jar']['sha256'] = '0' * 64
            else: release['evidence']['candidate.json']['sha256'] = '0' * 64
            self.bundle()
            with self.subTest(kind=kind), self.assertRaisesRegex(ValueError, 'Documentation'):
                self.inspect()

    def test_review_cannot_change_version_bundle_revision_or_claim_completion(self):
        for key, value in (('version', '0.1.5'), ('bundleSha256', '0' * 64),
                           ('documentationRevision', 10), ('releaseReady', True), ('format', True)):
            changed = self.review | {key: value}
            self.request['qualification']['sha256'] = self.write('qualification.json', changed)
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.inspect()

    def test_notes_must_be_signed_and_name_exact_version(self):
        self.request['releaseNotes']['sha256'] = self.write('notes.md', '# ZooGlass 0.1.4\nChanged notes.')
        with self.assertRaisesRegex(ValueError, 'signed release notes'):
            self.inspect()
        self.write('package/embedded/evidence/release-notes.md', '# ZooGlass 0.1.40\nWrong version.')
        self.request['releaseNotes']['sha256'] = self.write('notes.md', '# ZooGlass 0.1.40\nWrong version.')
        with self.assertRaisesRegex(ValueError, 'heading'):
            self.inspect()

    def test_tampered_request_duplicate_keys_and_unknown_fields_fail(self):
        pin = self.write('request.json', self.request)
        with self.assertRaisesRegex(ValueError, 'pin'):
            a.inspect_admission(self.root / 'request.json', '0' * 64)
        pin = self.write('request.json', '{"format":1,"format":1}')
        with self.assertRaisesRegex(ValueError, 'Duplicate'):
            a.inspect_admission(self.root / 'request.json', pin)
        self.request['extra'] = 'not admitted'
        with self.assertRaisesRegex(ValueError, 'fields'):
            self.inspect()

    def test_absolute_and_symlink_inputs_fail(self):
        self.request['candidate'] = str(self.root / 'candidate')
        with self.assertRaisesRegex(ValueError, 'relative'):
            self.inspect()
        (self.root / 'alias').symlink_to(self.root / 'candidate', target_is_directory=True)
        self.request['candidate'] = 'alias'
        with self.assertRaisesRegex(ValueError, 'Symlink'):
            self.inspect()


class VerificationBridgeTests(unittest.TestCase):
    def test_verification_children_do_not_inherit_publisher_token(self):
        with patch.dict(os.environ, {'ZOOGLASS_CENTRAL_TOKEN': 'fixture-not-a-secret'}), \
                patch.object(a.subprocess, 'run', return_value=subprocess.CompletedProcess([], 0, '{}')) as run:
            self.assertEqual(a.verify_reports(Path('candidate'), Path('prepared'), 'a' * 64, {}), {})
            self.assertNotIn('ZOOGLASS_CENTRAL_TOKEN', run.call_args.kwargs['env'])
            self.assertEqual(os.environ['ZOOGLASS_CENTRAL_TOKEN'], 'fixture-not-a-secret')
            self.assertIn('module.verify_report', run.call_args.args[0][3])
            self.assertTrue(run.call_args.kwargs['check'])
            self.assertEqual(run.call_args.kwargs['timeout'], 300)

    def test_report_worker_calls_all_three_validators_with_exact_inputs(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            module = """import os
from pathlib import Path
def verify_report(output, pin, candidate, prepared, prepared_pin):
    assert 'ZOOGLASS_CENTRAL_TOKEN' not in os.environ
    assert candidate == Path('candidate') and prepared == Path('prepared')
    assert prepared_pin == 'a' * 64 and pin == 'b' * 64
    return {'inputs': {'checked': output.name}}
"""
            for name in ('operational', 'example_qualification', 'ha_qualification'):
                (root / (name + '.py')).write_text(module)
            reports = {name: [name, 'b' * 64] for name in ('operational', 'examples', 'ha')}
            with patch.dict(os.environ, {'ZOOGLASS_CENTRAL_TOKEN': 'fixture-not-a-secret'}):
                result = subprocess.run([a.sys.executable, '-I', '-c', a.REPORT_CHECK, str(root),
                                         'candidate', 'prepared', 'a' * 64, json.dumps(reports)],
                                        check=True, capture_output=True, text=True,
                                        timeout=10, env=a.verification_environment())
            self.assertEqual(json.loads(result.stdout), {name: {'checked': name} for name in reports})

    def test_website_bridge_rechecks_checkout_receipt_and_child_result(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            raw = b'{"fixture":true}'
            (root / 'preview-receipt.json').write_bytes(raw)
            pin = sha256(raw).hexdigest()
            result = {'status': 'preview-verified', 'websiteCommit': 'a' * 40}
            with patch.object(a, 'clean_checkout') as clean, patch.object(a.subprocess, 'run',
                    return_value=subprocess.CompletedProcess([], 0, json.dumps(result))) as run, \
                    patch.dict(os.environ, {'ZOOGLASS_CENTRAL_TOKEN': 'fixture-not-a-secret'}):
                a.verify_website(root, 'a' * 40, root, 'b' * 64, root, pin)
                self.assertEqual(clean.call_count, 2)
                self.assertNotIn('ZOOGLASS_CENTRAL_TOKEN', run.call_args.kwargs['env'])
                self.assertIn('verify_existing(preview, identity, config)', run.call_args.args[0][3])
                run.return_value.stdout = '{}'
                with self.assertRaisesRegex(ValueError, 'verification result'):
                    a.verify_website(root, 'a' * 40, root, 'b' * 64, root, pin)
                with self.assertRaisesRegex(ValueError, 'pin'):
                    a.verify_website(root, 'a' * 40, root, 'b' * 64, root, '0' * 64)

    def test_token_owning_caller_isolates_entire_admission_without_mutation(self):
        value = {'summary': {'status': 'admitted-for-staging'}, 'package': '/fixture/package',
                 'package_sha256': 'a' * 64, 'keyring': '/fixture/keyring', 'fingerprint': 'A' * 40,
                 'embedded_manifest_sha256': 'b' * 64, 'input_paths': ['/fixture/request'], 'browser_directory': '/fixture/browser'}
        for token in ('ZOOGLASS_CENTRAL_TOKEN', 'ZOOGLASS_GITHUB_TOKEN', 'NPM_TOKEN', 'NODE_AUTH_TOKEN'):
            with self.subTest(token=token), patch.dict(os.environ, {token: 'fixture-not-a-secret'}, clear=True), \
                    patch.object(a.subprocess, 'run', return_value=subprocess.CompletedProcess([], 0, json.dumps(value))) as run:
                admitted = a.inspect_admission('/fixture/request', 'c' * 64)
                self.assertEqual(admitted.package, Path('/fixture/package'))
                self.assertEqual(admitted.browser_directory, Path('/fixture/browser'))
                self.assertNotIn('ZOOGLASS_CENTRAL_TOKEN', run.call_args.kwargs['env'])
                self.assertNotIn('ZOOGLASS_GITHUB_TOKEN', run.call_args.kwargs['env'])
                self.assertNotIn(token, run.call_args.kwargs['env'])
                self.assertNotIn('fixture-not-a-secret', str(run.call_args.args))
                self.assertEqual(os.environ[token], 'fixture-not-a-secret')

    def test_child_failure_is_not_admitted(self):
        with patch.object(a.subprocess, 'run', side_effect=subprocess.CalledProcessError(1, 'fixture')):
            with self.assertRaises(subprocess.CalledProcessError):
                a.verify_reports(Path('candidate'), Path('prepared'), 'a' * 64, {})


if __name__ == '__main__':
    unittest.main()

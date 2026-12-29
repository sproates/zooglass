"""Qualification boundaries and failures; no builds or downloads."""
from copy import deepcopy
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import subprocess
import tarfile
import tempfile
import unittest
from unittest.mock import patch, Mock

import qualification
import published_baseline
from published_baselines import published_baseline as recognised
from prepare_qualification import baseline_archive, extract_baseline
from service_checks import expect_startup_failure
from compatibility_manifest import write_json, digest


class BaselineTests(unittest.TestCase):
    def test_recognises_real_published_identity_but_rejects_substitution(self):
        record = published_baseline.required_record('0.1.4')
        previous = {'coordinates': {'groupId': 'io.zooglass', 'artifactId': 'zooglass-embedded', 'version': '0.1.3'},
                    'source': {'commit': '44dfe50d859958da000d8db57f4e632764468f58'}}
        self.assertTrue(recognised(previous, record['baselineManifestSha256']))
        self.assertFalse(recognised(previous, '0' * 64))
        for key, value in (('version', '0.1.4'), ('version', '0.1.2')):
            changed = deepcopy(previous); changed['coordinates'][key] = value
            with self.assertRaisesRegex(ValueError, 'identity differs'):
                recognised(changed, record['baselineManifestSha256'])
        previous['source']['commit'] = 'a' * 40
        with self.assertRaisesRegex(ValueError, 'identity differs'):
            recognised(previous, record['baselineManifestSha256'])
        with self.assertRaisesRegex(ValueError, 'predecessor policy'):
            published_baseline.required_record('0.1.7')

    def test_output_patch_requires_the_published_015_consumer(self):
        record = published_baseline.required_record('0.1.6')
        self.assertEqual(record['coordinates'], 'io.zooglass:zooglass-embedded:0.1.5')
        self.assertEqual(record['sourceCommit'], 'd5ddb28b5f36595397abab177a6ec1128ec380dc')
        older = published_baseline.required_record('0.1.5')
        self.assertEqual(record['librarySha256'], older['librarySha256'])
        self.assertNotEqual(record['baselineManifestSha256'], older['baselineManifestSha256'])
        self.assertEqual(record['assets']['compatibility-baseline.tar.gz']['url'],
                         'https://github.com/sproates/zooglass/releases/download/'
                         'embedded-baseline-0.1.5/compatibility-baseline.tar.gz')

    def test_first_browser_patch_requires_the_coordinated_predecessor(self):
        record = published_baseline.required_record('0.1.5')
        previous = {'coordinates': {'groupId': 'io.zooglass', 'artifactId': 'zooglass-embedded', 'version': '0.1.4'},
                    'source': {'commit': '269add5790936fb581f28a21723a5cbb4c82d2a3'}}
        pin = record['baselineManifestSha256']
        self.assertTrue(recognised(previous, pin))
        self.assertNotEqual(pin, published_baseline.required_record('0.1.4')['baselineManifestSha256'])
        jar = 'zooglass-embedded-0.1.4.jar'
        previous['payload'] = {jar: record['librarySha256']}
        manifest = {'candidateManifestSha256': record['candidateManifestSha256']}
        with patch.object(published_baseline, 'verify_baseline', return_value=(manifest, previous)) as verify:
            self.assertEqual(published_baseline.require_baseline(Path('fixture'), '0.1.5'), record)
            verify.assert_called_once_with(Path('fixture'), pin)
            for target, key in ((manifest, 'candidateManifestSha256'), (previous['payload'], jar)):
                with self.subTest(key=key), patch.dict(target, {key: '0' * 64}), \
                        self.assertRaisesRegex(ValueError, 'published bytes'):
                    published_baseline.require_baseline(Path('fixture'), '0.1.5')

    def test_first_browser_patch_downloads_only_the_pinned_archive(self):
        record = published_baseline.required_record('0.1.5')
        asset = record['assets']['compatibility-baseline.tar.gz']
        url = ('https://github.com/sproates/zooglass/releases/download/'
               'embedded-baseline-0.1.4/compatibility-baseline.tar.gz')
        with tempfile.TemporaryDirectory() as cache, patch('prepare_qualification.urlopen') as network:
            network.return_value = BytesIO(b'changed archive')
            with self.assertRaisesRegex(ValueError, 'Downloaded published baseline archive hash'):
                baseline_archive(cache, record)
            self.assertEqual(network.call_args.args[0].full_url, url)
            self.assertEqual(list(Path(cache).iterdir()), [])
            data = b'fixture archive'
            asset['sha256'] = sha256(data).hexdigest()
            network.return_value = BytesIO(data)
            archive = baseline_archive(cache, record)
            self.assertEqual(archive.read_bytes(), data)
            self.assertEqual(baseline_archive(cache, record), archive)
            self.assertEqual(network.call_count, 2)

    def test_missing_retained_archive_never_falls_back_to_an_older_download(self):
        record = published_baseline.required_record('0.1.5')
        record['assets']['compatibility-baseline.tar.gz'].pop('url', None)
        with tempfile.TemporaryDirectory() as cache, patch('prepare_qualification.urlopen') as network:
            with self.assertRaisesRegex(ValueError, 'retained archive'):
                baseline_archive(cache, record)
            network.assert_not_called()

    def test_unpinned_archive_is_rejected_without_using_network(self):
        with tempfile.TemporaryDirectory() as temporary:
            cache = Path(temporary)
            record = {'assets': {'compatibility-baseline.tar.gz': {'sha256': 'a' * 64, 'url': 'unused'}}}
            (cache / ('a' * 64 + '.tar.gz')).write_bytes(b'wrong')
            with patch('prepare_qualification.urlopen') as network, self.assertRaisesRegex(ValueError, 'hash differs'):
                baseline_archive(cache, record)
            network.assert_not_called()

    def test_tar_links_and_noncanonical_paths_are_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            for name, kind in (('../outside', tarfile.REGTYPE), ('baseline//x', tarfile.REGTYPE),
                               ('baseline/link', tarfile.SYMTYPE)):
                archive = root / 'input.tar.gz'
                with tarfile.open(archive, 'w:gz') as output:
                    member = tarfile.TarInfo(name); member.type = kind; member.linkname = '/outside'
                    output.addfile(member, BytesIO())
                with self.subTest(name=name), self.assertRaisesRegex(ValueError, 'Unsafe'):
                    extract_baseline(archive, root / 'extracted')


def compatibility_evidence(bound):
    return {
        'format': 1, 'status': 'passed', 'qualification': 'published-release-baseline',
        'publishedReleaseCompatibility': True, 'javaRuntime': bound['tools']['java'],
        'baselineManifestSha256': bound['baselineManifestSha256'],
        'candidateManifestSha256': bound['embeddedManifestSha256'],
        'preparedManifestSha256': bound['preparedManifestSha256'],
        'baseline': deepcopy(bound['baseline']),
        'candidate': {'coordinates': {'groupId': 'io.zooglass', 'artifactId': 'zooglass-embedded',
                                      'version': bound['version']}, 'sourceCommit': bound['sourceCommit']},
        'apiPolicy': 'exact public signatures',
        'storePolicy': 'baseline-to-candidate only; reopen before retries and continued writes',
        'results': {
            'binary': {'mode': 'reopen', 'assertionsPassed': True, 'baselineVersion': 7, 'finalVersion': 13},
            'source': {'mode': 'reopen', 'assertionsPassed': True, 'baselineVersion': 7, 'finalVersion': 13}},
    }


class PreparationBindingTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.candidate, self.prepared = self.root / 'candidate', self.root / 'prepared'
        for directory in (self.candidate / 'first', self.candidate / 'combined',
                          self.prepared / 'baseline', self.prepared / 'recompiled/example'):
            directory.mkdir(parents=True)
        (self.candidate / 'first/manifest.json').write_text('{"candidate":"fixture"}')
        (self.candidate / 'combined/manifest.json').write_text('{"combined":"fixture"}')
        self.consumer = self.prepared / 'recompiled/example/CompatibilityProbe.class'
        self.consumer.write_bytes(b'prepared consumer')
        self.api = self.prepared / 'candidate-api.json'; self.api.write_text('{"api":"fixture"}')
        self.record = published_baseline.required_record('0.1.4')
        self.manifest = {'format': 1, 'baselineSha256': self.record['baselineManifestSha256'],
                         'candidateManifestSha256': digest(self.candidate / 'first/manifest.json'),
                         'compiler': 'javac 25', 'files': {
                             'recompiled/example/CompatibilityProbe.class': digest(self.consumer),
                             'candidate-api.json': digest(self.api)}}
        self.save_manifest()
        value = {'version': '0.1.4', 'source': {'commit': 'b' * 40},
                 'tools': {'java': 'openjdk version "25"', 'javac': 'javac 25'}}
        self.enterContext(patch.object(qualification, 'verify_candidate', return_value=value))
        self.enterContext(patch.object(qualification, 'verify_distribution', return_value={}))
        self.enterContext(patch.object(qualification, 'require_baseline', return_value=self.record))

    def save_manifest(self):
        write_json(self.prepared / 'manifest.json', self.manifest)
        self.pin = digest(self.prepared / 'manifest.json')

    def test_binding_rejects_changed_prepared_bytes_with_unchanged_manifest(self):
        qualification.bindings(self.candidate, self.prepared, self.pin)
        for path in (self.consumer, self.api):
            original = path.read_bytes()
            path.write_bytes(original + b'changed')
            with self.subTest(path=path.name), self.assertRaisesRegex(ValueError, 'Changed recompiled'):
                qualification.bindings(self.candidate, self.prepared, self.pin)
            path.write_bytes(original)

    def test_binding_requires_matching_compiler_and_candidate_identity(self):
        for field, value, reason in (('compiler', 'javac 24', 'compiler'),
                                     ('candidateManifestSha256', '0' * 64, 'Stale candidate')):
            original = self.manifest[field]
            self.manifest[field] = value; self.save_manifest()
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, reason):
                qualification.bindings(self.candidate, self.prepared, self.pin)
            self.manifest[field] = original; self.save_manifest()

    def test_final_qualification_check_rejects_changed_preparation(self):
        # Keep fixture expectations independent of the binding implementation.
        bound = qualification.bindings(self.candidate, self.prepared, self.pin)
        bound.update(embeddedManifestSha256=digest(self.candidate / 'first/manifest.json'),
                     baseline={'coordinates': {'groupId': 'io.zooglass', 'artifactId': 'zooglass-embedded',
                                                'version': '0.1.3'}, 'sourceCommit': self.record['sourceCommit']})
        def changed_checks(root, logs):
            self.consumer.write_bytes(b'changed after compatibility ran')
            logs.mkdir(); (logs / 'orders.log').write_text('evidence')
            return [{'name': name, 'status': 'passed'} for name in qualification.CHECKS]
        output = self.root / 'result'
        with patch.object(qualification, 'verify_compatibility', return_value=compatibility_evidence(bound)), \
                patch.object(qualification.subprocess, 'check_output', return_value='v26.14.0'), \
                patch.object(qualification, 'run_checks', side_effect=changed_checks):
            with self.assertRaisesRegex(ValueError, 'Changed recompiled'):
                qualification.qualify(self.candidate, self.prepared, self.pin, output)
        self.assertEqual(json.loads((output / 'report.json').read_text())['status'], 'failed')

    def test_report_verification_rejects_changed_preparation(self):
        bound = qualification.bindings(self.candidate, self.prepared, self.pin)
        bound.update(embeddedManifestSha256=digest(self.candidate / 'first/manifest.json'),
                     baseline={'coordinates': {'groupId': 'io.zooglass', 'artifactId': 'zooglass-embedded',
                                                'version': '0.1.3'}, 'sourceCommit': self.record['sourceCommit']})
        output = self.root / 'result'; (output / 'logs').mkdir(parents=True)
        report = {'format': 1, 'scope': qualification.SCOPE, 'releaseReady': False,
                  'pending': qualification.PENDING, 'status': 'passed',
                  'inputs': qualification.bindings(self.candidate, self.prepared, self.pin),
                  'checks': [{'name': name, 'status': 'passed'} for name in qualification.CHECKS],
                  'embedded': compatibility_evidence(bound), 'node': 'v26.14.0', 'logs': {}}
        write_json(output / 'report.json', report)
        report_pin = digest(output / 'report.json')
        qualification.verify_report(output, self.candidate, self.prepared, self.pin, report_pin)
        self.api.write_text('{"api":"changed"}')
        with self.assertRaisesRegex(ValueError, 'Changed recompiled'):
            qualification.verify_report(output, self.candidate, self.prepared, self.pin, report_pin)


class QualificationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.candidate, self.prepared = self.root / 'candidate', self.root / 'prepared'
        record = published_baseline.required_record('0.1.4')
        self.bound = {'baselineManifestSha256': record['baselineManifestSha256'], 'sourceCommit': 'b' * 40,
                      'embeddedManifestSha256': 'd' * 64, 'preparedManifestSha256': 'c' * 64,
                      'version': '0.1.4', 'tools': {'java': 'openjdk version "25"', 'javac': 'javac 25'},
                      'baseline': {'coordinates': {'groupId': 'io.zooglass', 'artifactId': 'zooglass-embedded',
                                                   'version': '0.1.3'}, 'sourceCommit': record['sourceCommit']}}
        self.enterContext(patch.object(qualification, 'bindings', return_value=self.bound))
        self.compatibility = self.enterContext(patch.object(qualification, 'verify_compatibility',
            return_value=compatibility_evidence(self.bound)))
        self.enterContext(patch.object(qualification.subprocess, 'check_output', return_value='v26.14.0\n'))
        def checks(root, logs):
            logs.mkdir(); (logs / 'orders.log').write_text('evidence')
            return [{'name': name, 'status': 'passed'} for name in qualification.CHECKS]
        self.checks = self.enterContext(patch.object(qualification, 'run_checks', side_effect=checks))

    def test_pass_is_explicitly_local_and_bound_to_inputs_and_log_bytes(self):
        output = self.root / 'report'
        report = qualification.qualify(self.candidate, self.prepared, 'c' * 64, output)
        self.assertEqual(report['status'], 'passed')
        self.assertIs(report['releaseReady'], False)
        self.assertIn('postgresql-ha', report['pending'])
        pin = sha256((output / 'report.json').read_bytes()).hexdigest()
        qualification.verify_report(output, self.candidate, self.prepared, 'c' * 64, pin)
        (output / 'logs/orders.log').write_text('changed')
        with self.assertRaisesRegex(ValueError, 'incomplete'):
            qualification.verify_report(output, self.candidate, self.prepared, 'c' * 64, pin)

    def test_failure_never_leaves_a_passed_report(self):
        self.checks.side_effect = RuntimeError('occupied-port was not observed')
        output = self.root / 'failed'
        with self.assertRaisesRegex(RuntimeError, 'occupied-port'):
            qualification.qualify(self.candidate, self.prepared, 'c' * 64, output)
        report = json.loads((output / 'report.json').read_text())
        self.assertEqual(report['status'], 'failed')
        self.assertEqual(report['failure']['phase'], 'service-checks')
        self.assertIs(report['releaseReady'], False)

    def test_self_baseline_cannot_pass_and_no_service_is_started(self):
        self.compatibility.return_value = {'publishedReleaseCompatibility': False}
        with self.assertRaisesRegex(ValueError, 'Published predecessor'):
            qualification.qualify(self.candidate, self.prepared, 'c' * 64, self.root / 'failed')
        self.checks.assert_not_called()

    def test_missing_check_or_reused_output_is_rejected(self):
        self.checks.side_effect = lambda root, logs: []
        output = self.root / 'failed'
        with self.assertRaisesRegex(ValueError, 'incomplete'):
            qualification.qualify(self.candidate, self.prepared, 'c' * 64, output)
        with self.assertRaisesRegex(ValueError, 'new qualification'):
            qualification.qualify(self.candidate, self.prepared, 'c' * 64, output)

    def test_tampered_report_pin_is_rejected(self):
        output = self.root / 'report'
        qualification.qualify(self.candidate, self.prepared, 'c' * 64, output)
        with self.assertRaisesRegex(ValueError, 'retained pin'):
            qualification.verify_report(output, self.candidate, self.prepared, 'c' * 64, '0' * 64)

    def evidence_for(self, version):
        bound = deepcopy(self.bound)
        bound['version'] = version
        bound.update(published_baseline.baseline_bindings(version, published_baseline.required_record(version)))
        return bound, compatibility_evidence(bound)

    def test_published_browser_release_still_requires_exact_signatures(self):
        bound, evidence = self.evidence_for('0.1.5')
        qualification.validate_embedded(evidence, bound)
        evidence['apiPolicy'] = qualification.OUTPUT_POLICY
        with self.assertRaises(ValueError):
            qualification.validate_embedded(evidence, bound)

    def test_output_candidate_requires_the_reviewed_policy(self):
        bound, evidence = self.evidence_for('0.1.6')
        with self.assertRaises(ValueError):
            qualification.validate_embedded(evidence, bound)
        evidence['apiPolicy'] = qualification.OUTPUT_POLICY
        qualification.validate_embedded(evidence, bound)

    def test_report_requires_complete_published_embedded_evidence(self):
        output = self.root / 'report'
        original = qualification.qualify(self.candidate, self.prepared, 'c' * 64, output)
        cases = [('missing embedded', None)]
        for field in original['embedded']:
            value = deepcopy(original['embedded']); del value[field]
            cases.append(('missing ' + field, value))
        for field, value in (('status', 'failed'), ('publishedReleaseCompatibility', False),
                             ('candidateManifestSha256', '0' * 64), ('baselineManifestSha256', '0' * 64),
                             ('preparedManifestSha256', '0' * 64), ('javaRuntime', 'java 24'),
                             ('apiPolicy', 'unreviewed additive change'),
                             ('baseline', {'coordinates': {'version': '0.1.4'}}),
                             ('candidate', {'coordinates': {'version': '0.1.5'}})):
            evidence = deepcopy(original['embedded']); evidence[field] = value
            cases.append(('wrong ' + field, evidence))
        for consumer in ('binary', 'source'):
            evidence = deepcopy(original['embedded']); evidence['results'][consumer]['finalVersion'] = 7
            cases.append(('failed ' + consumer, evidence))
        for label, evidence in cases:
            report = deepcopy(original)
            if evidence is None:
                del report['embedded']
            else:
                report['embedded'] = evidence
            write_json(output / 'report.json', report)
            with self.subTest(case=label), self.assertRaisesRegex(ValueError, 'embedded compatibility'):
                qualification.verify_report(output, self.candidate, self.prepared, 'c' * 64,
                                            digest(output / 'report.json'))

    def test_report_requires_valid_node_version_evidence(self):
        output = self.root / 'report'
        original = qualification.qualify(self.candidate, self.prepared, 'c' * 64, output)
        for node in (None, 'v25.0.0', 'v26.invalid', 'v26.1.0\n', 'v26.1.0-beta', 26):
            report = deepcopy(original)
            if node is None:
                del report['node']
            else:
                report['node'] = node
            write_json(output / 'report.json', report)
            with self.subTest(node=node), self.assertRaisesRegex(ValueError, 'Node 26'):
                qualification.verify_report(output, self.candidate, self.prepared, 'c' * 64,
                                            digest(output / 'report.json'))


class ProcessFailureTests(unittest.TestCase):
    def test_startup_timeout_kills_and_reaps_child(self):
        process = Mock()
        process.wait.side_effect = [subprocess.TimeoutExpired('java', 60), 1]
        process.poll.return_value = None
        with tempfile.TemporaryDirectory() as temporary, patch('service_checks.subprocess.Popen', return_value=process):
            root = Path(temporary)
            with self.assertRaises(subprocess.TimeoutExpired):
                expect_startup_failure(root / 'prepared.jar', root, [], 'expected reason', root / 'log')
        process.kill.assert_called_once()
        self.assertEqual(process.wait.call_count, 2)

    def test_unrelated_nonzero_exit_does_not_qualify_expected_failure(self):
        process = Mock(); process.wait.return_value = 1; process.poll.return_value = 1
        with tempfile.TemporaryDirectory() as temporary, patch('service_checks.subprocess.Popen', return_value=process):
            root = Path(temporary)
            with self.assertRaisesRegex(AssertionError, 'not observed'):
                expect_startup_failure(root / 'prepared.jar', root, [], 'occupied port', root / 'log')


class ServiceArchiveBoundaryTests(unittest.TestCase):
    def test_candidate_verification_surrounds_archive_execution(self):
        import service_checks
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / 'combined').mkdir()
            (root / 'combined/manifest.json').write_text('{"version":"0.1.4"}')
            calls = []
            results = [{'name': 'fixture', 'status': 'passed'}]
            def execute(archive, version, logs):
                self.assertEqual(archive, root / 'distribution/zooglass-0.1.4-service.zip')
                self.assertEqual(version, '0.1.4')
                self.assertEqual(logs, root / 'logs')
                calls.append('execute')
                return results
            with patch.object(service_checks, 'verify', side_effect=lambda *args: calls.append('verify')), \
                    patch.object(service_checks, 'run_archive_checks', side_effect=execute):
                self.assertEqual(service_checks.run_checks(root, root / 'logs'), results)
            self.assertEqual(calls, ['verify', 'execute', 'verify'])


if __name__ == '__main__':
    unittest.main()

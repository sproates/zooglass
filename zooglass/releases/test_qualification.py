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
            published_baseline.required_record('0.1.5')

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


class QualificationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.candidate, self.prepared = self.root / 'candidate', self.root / 'prepared'
        self.bound = {'baselineManifestSha256': 'a' * 64, 'sourceCommit': 'b' * 40}
        self.enterContext(patch.object(qualification, 'bindings', return_value=self.bound))
        self.compatibility = self.enterContext(patch.object(qualification, 'verify_compatibility',
            return_value={'publishedReleaseCompatibility': True, 'status': 'passed'}))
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


if __name__ == '__main__':
    unittest.main()

"""Example admission boundaries without building or executing services, brokers or browsers."""
from copy import deepcopy
import json
from pathlib import Path
import os
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import example_inputs as inputs
import example_qualification as qualification
from compatibility_manifest import digest, write_json


def tap(name):
    count = qualification.TEST_COUNTS[name]
    return ('TAP version 13\n'
            + ''.join(f'ok {i} - {title}\n' for i, title in enumerate(qualification.TEST_NAMES[name], 1))
            + f'1..{count}\n# tests {count}\n# pass {count}\n'
            + '# fail 0\n# cancelled 0\n# skipped 0\n# todo 0\n')


class ExampleQualificationTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.prepared = self.root / 'prepared'
        self.prepared.mkdir()
        (self.prepared / 'service.jar').write_bytes(b'release executable')
        self.bound = {'serviceSha256': digest(self.prepared / 'service.jar')}
        self.harness = {'browser': {'sha256': 'a' * 64}, 'adapters': {'kafka': 'b' * 64}, 'images': {}}
        self.enterContext(patch.object(qualification, 'WORKBENCH', self.root / 'workbench'))
        self.verify = self.enterContext(patch.object(qualification, 'verify', return_value=self.bound))
        self.identity = self.enterContext(patch.object(qualification, 'harness_identity', return_value=self.harness))
        self.enterContext(patch.object(qualification, 'require_images'))
        self.executed_copies = []
        self.run = self.enterContext(patch.object(qualification, 'command', side_effect=self.command))

    def command(self, args, log, env, timeout, *, cwd):
        self.assertEqual(cwd, self.root / 'workbench')
        self.assertEqual(args[:5], ['node', '--import', 'tsx', '--test', '--test-reporter=tap'])
        self.assertEqual(args[5], qualification.CHECKS[log.stem])
        self.assertEqual(timeout, 300)
        copied = Path(env['ZOOGLASS_PREPARED_SERVICE']) / 'target/zooglass.jar'
        self.assertEqual(copied.read_bytes(), b'release executable')
        self.assertEqual(env['ZOOGLASS_RELEASE_JAR_SHA256'], self.bound['serviceSha256'])
        self.executed_copies.append(copied)
        log.write_text(tap(log.stem))

    def qualify(self):
        return qualification.qualify(self.root / 'candidate', self.prepared, 'c' * 64, self.root / 'report')

    def verify_report(self):
        output = self.root / 'report'
        return qualification.verify_report(output, digest(output / 'report.json'),
                                           self.root / 'candidate', self.prepared, 'c' * 64)

    def test_two_exact_test_admissions_close_the_report_and_remove_service_copy(self):
        report = self.qualify()
        self.assertEqual(report['status'], 'passed')
        self.assertFalse(report['releaseReady'])
        self.assertEqual(self.run.call_count, 2)
        self.assertEqual(self.verify.call_count, 2)
        self.assertEqual(self.identity.call_count, 2)
        self.assertTrue(all(not copied.parent.parent.exists() for copied in self.executed_copies))
        self.assertEqual(self.verify_report(), report)

    def test_skip_or_timeout_fails_without_advancing_and_removes_owned_copy(self):
        for skip in (True, False):
            with self.subTest(skip=skip):
                def fail(args, log, env, timeout, *, cwd):
                    self.command(args, log, env, timeout, cwd=cwd)
                    if skip:
                        log.write_text(tap(log.stem).replace('# pass 1', '# pass 0').replace('# skipped 0', '# skipped 1'))
                    else:
                        raise subprocess.TimeoutExpired(args, timeout)
                self.run.side_effect = fail
                with self.assertRaises((ValueError, subprocess.TimeoutExpired)):
                    self.qualify()
                self.assertEqual(self.run.call_count, 1)
                report = json.loads((self.root / 'report/report.json').read_text())
                self.assertEqual(report['status'], 'failed')
                self.assertEqual(report['checks'], [])
                self.assertEqual(report['failure']['phase'], 'mixed-orders')
                self.assertTrue(all(not copied.parent.parent.exists() for copied in self.executed_copies))
                self.assertEqual(set(report['evidence']), {'mixed-orders.log'})
                shutil.rmtree(self.root / 'report')
                self.run.reset_mock()

    def test_executed_copy_and_after_run_inputs_must_remain_equal(self):
        def changed(args, log, env, timeout, *, cwd):
            self.command(args, log, env, timeout, cwd=cwd)
            self.executed_copies[-1].write_bytes(b'replaced executable')
        self.run.side_effect = changed
        with self.assertRaisesRegex(ValueError, 'service copy changed'):
            self.qualify()
        self.assertEqual(self.run.call_count, 1)
        self.assertFalse(self.executed_copies[-1].parent.parent.exists())

    def test_harness_drift_after_successful_tests_cannot_produce_passed_report(self):
        self.identity.side_effect = [self.harness, {**self.harness, 'browser': {'sha256': 'd' * 64}}]
        with self.assertRaisesRegex(ValueError, 'inputs changed'):
            self.qualify()
        report = json.loads((self.root / 'report/report.json').read_text())
        self.assertEqual(report['status'], 'failed')
        self.assertEqual(report['failure']['phase'], 'input-recheck')

    def test_rehashed_log_or_report_claims_still_require_complete_named_tests(self):
        self.qualify()
        output = self.root / 'report'
        original = json.loads((output / 'report.json').read_text())
        log = output / 'logs/mixed-orders.log'
        for raw in (tap('mixed-orders').replace('ok 1 - ', 'not ok 1 - '),
                    tap('mixed-orders').replace('1..1', '1..0'),
                    tap('mixed-orders').replace(qualification.TEST_NAMES['mixed-orders'][0], 'different test'),
                    tap('mixed-orders').replace('\n1..1', ' # SKIP not run\n1..1'),
                    tap('mixed-orders') + '# pass 1\n',
                    tap('mixed-orders') + 'Bail out! failure\n'):
            with self.subTest(raw=raw):
                log.write_text(raw)
                changed = deepcopy(original)
                changed['evidence']['mixed-orders.log'] = digest(log)
                write_json(output / 'report.json', changed)
                with self.assertRaises(ValueError):
                    self.verify_report()
        log.write_text(tap('mixed-orders'))
        changed = deepcopy(original)
        changed['failure'] = {'phase': 'mixed-orders', 'kind': 'RuntimeError'}
        write_json(output / 'report.json', changed)
        with self.assertRaisesRegex(ValueError, 'Incomplete'):
            self.verify_report()

    def test_closed_evidence_rejects_extra_files_and_symlinks(self):
        self.qualify()
        extra = self.root / 'report/private-key.pem'
        extra.write_text('must not be retained')
        with self.assertRaisesRegex(ValueError, 'inventory'):
            self.verify_report()
        extra.unlink()
        log = self.root / 'report/logs/mixed-orders.log'
        log.unlink()
        log.symlink_to(self.prepared / 'service.jar')
        with self.assertRaisesRegex(ValueError, 'symlinks'):
            self.verify_report()


class ExampleInputTests(unittest.TestCase):
    def test_adapter_manifests_are_pinned_and_actual_preparation_is_checked(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            for name in ('kafka', 'rabbitmq'):
                manifest = root / 'adapters' / name / 'target/prepared.json'
                manifest.parent.mkdir(parents=True)
                manifest.write_text('{}')
            with patch.object(inputs, 'ROOT', root), patch.object(inputs.subprocess, 'run') as run:
                self.assertEqual(set(inputs.adapters()), {'kafka', 'rabbitmq'})
                self.assertEqual([call.args[0] for call in run.call_args_list],
                                 [['python3', str(root / 'adapters' / name / 'artifacts.py'), '--check']
                                  for name in ('kafka', 'rabbitmq')])
                run.side_effect = subprocess.CalledProcessError(1, 'verify')
                with self.assertRaises(subprocess.CalledProcessError):
                    inputs.adapters()
                run.side_effect = lambda *args, **kwargs: (root / 'adapters/kafka/target/prepared.json').write_text('changed')
                with self.assertRaisesRegex(ValueError, 'changed during verification'):
                    inputs.adapters()

    def test_browser_identity_hashes_the_actual_launch_executable_and_detects_change(self):
        with tempfile.TemporaryDirectory() as temporary:
            executable = Path(temporary) / 'chrome'
            executable.write_bytes(b'browser executable')
            with patch.object(inputs.subprocess, 'check_output', side_effect=[json.dumps(str(executable)), 'Chromium 1\n']) as run:
                result = inputs.browser_identity()
                self.assertEqual(result, {'executable': str(executable), 'sha256': digest(executable), 'version': 'Chromium 1'})
                self.assertEqual(run.call_args_list[1].args[0], [str(executable), '--version'])
            def changed(args, **kwargs):
                if args[0] == 'node':
                    return json.dumps(str(executable))
                executable.write_bytes(b'changed browser')
                return 'Chromium 2'
            with patch.object(inputs.subprocess, 'check_output', side_effect=changed):
                with self.assertRaisesRegex(ValueError, 'changed during identity'):
                    inputs.browser_identity()

    def test_required_fixture_entrypoints_are_part_of_the_harness_closure(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            for relative in inputs.HARNESS_DIRECTORIES:
                (root / relative).mkdir(parents=True, exist_ok=True)
            for relative in ('workbench/package.json', 'workbench/package-lock.json',
                             'clients/browser/zooglass-browser.ts', 'clients/browser/tsconfig.json',
                             'clients/browser/package.json', 'demos/order-tracker/tsconfig.json', 'clients/node/package.json',
                             'clients/node/package-lock.json', *inputs.BROKERS.values()):
                (root / relative).write_text('{}')
            for name in ('playwright', 'playwright-core', 'ws', 'tsx', 'esbuild', '@esbuild/platform'):
                package = root / 'workbench/node_modules' / name
                package.mkdir(parents=True)
                (package / 'package.json').write_text('{}')
            viewer = root / 'clients/browser/dist/browser/zooglass-browser.js'
            viewer.parent.mkdir(parents=True, exist_ok=True)
            viewer.write_text('original viewer')
            fixture = root / 'adapters/rabbitmq/test/serve.py'
            fixture.write_text('original fixture')
            with patch.object(inputs, 'ROOT', root), patch.object(inputs, 'WORKBENCH', root / 'workbench'):
                original = inputs.harness_files()
                self.assertEqual(original['adapters/rabbitmq/test/serve.py'], digest(fixture))
                self.assertEqual(original['clients/browser/dist/browser/zooglass-browser.js'], digest(viewer))
                viewer.write_text('changed viewer')
                self.assertNotEqual(inputs.harness_files(), original)
                viewer.write_text('original viewer')
                fixture.write_text('changed fixture')
                self.assertNotEqual(inputs.harness_files(), original)
                fixture.unlink()
                fixture.symlink_to(root / 'workbench/package.json')
                with self.assertRaisesRegex(ValueError, 'symlinks'):
                    inputs.harness_files()

    def test_path_adapter_java_is_distinct_from_java_home_service_selection(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            home = root / 'service-jdk'
            path_java = root / 'adapter-jdk/bin/java'
            path_python = root / 'python/bin/python3'
            with patch.dict(os.environ, {'JAVA_HOME': str(home)}), \
                    patch.object(inputs.shutil, 'which', side_effect=lambda name: str(path_java if name == 'java' else path_python)), \
                    patch.object(inputs.subprocess, 'check_output', side_effect=lambda args, **kwargs: str(args[0]) + ' version'):
                service = inputs.selected_java_identity()
                adapter = inputs.path_tool_identity('java')
                fixture = inputs.path_tool_identity('python3')
            self.assertEqual(service['executable'], str(home / 'bin/java'))
            self.assertEqual(adapter['executable'], str(path_java))
            self.assertEqual(fixture['executable'], str(path_python))
            self.assertNotEqual(service, adapter)


if __name__ == '__main__':
    unittest.main()

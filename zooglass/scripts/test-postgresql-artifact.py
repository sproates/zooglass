"""Pinned PostgreSQL client artifact selection; no Docker, Java or builds."""
from hashlib import sha256
import importlib.util
import io
from contextlib import redirect_stdout
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('postgres_runner', Path(__file__).with_name('test-postgresql.py'))
runner = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runner)


class ArtifactSelectionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.service = self.root / 'service'; (self.service / 'target').mkdir(parents=True)
        (self.service / 'target/zooglass.jar').write_bytes(b'default snapshot')
        self.jar = self.root / 'candidate.jar'; self.jar.write_bytes(b'candidate bytes')
        self.pin = sha256(self.jar.read_bytes()).hexdigest()
        self.enterContext(patch.object(runner, 'SERVICE', self.service))
        self.calls = []
        self.change_after_run = False
        self.cleanup_fails = False
        self.enterContext(patch.object(runner, 'command', side_effect=self.command))

    def command(self, arguments, **options):
        self.calls.append((arguments, options))
        stdout, code = '', 0
        if arguments[:2] == ['docker', 'port']: stdout = '127.0.0.1:12345\n'
        if arguments[0] == 'docker' and 'SHOW server_version' in arguments: stdout = '18.7\n'
        if arguments[0] == 'node' and self.change_after_run: self.jar.write_bytes(b'changed')
        if self.cleanup_fails:
            if arguments[:2] == ['docker', 'rm']: code = 1
            if arguments[:3] == ['docker', 'container', 'ls']: stdout = 'fixture-still-exists\n'
        return subprocess.CompletedProcess(arguments, code, stdout, '')

    def run_main(self, extra):
        with patch.object(sys, 'argv', ['test-postgresql.py', '--node-client', *extra]), redirect_stdout(io.StringIO()):
            return runner.main()

    def override(self):
        return ['--service-jar', str(self.jar), '--service-sha256', self.pin]

    def test_explicit_artifact_and_pin_are_forwarded_without_snapshot_fallback(self):
        self.assertEqual(0, self.run_main(self.override()))
        environment = next(options['env'] for args, options in self.calls if args[0] == 'node')
        self.assertEqual(str(self.jar), environment['ZOOGLASS_SERVICE_JAR'])
        self.assertIn('--pull=never', next(args for args, _ in self.calls if args[:2] == ['docker', 'create']))
        self.assertEqual(self.pin, environment['ZOOGLASS_SERVICE_SHA256'])

    def test_default_node_suite_still_selects_prepared_snapshot_and_overrides_inherited_selection(self):
        with patch.dict('os.environ', {'ZOOGLASS_SERVICE_JAR': 'wrong', 'ZOOGLASS_SERVICE_SHA256': 'wrong'}):
            self.assertEqual(0, self.run_main([]))
        environment = next(options['env'] for args, options in self.calls if args[0] == 'node')
        self.assertEqual(str(self.service / 'target/zooglass.jar'), environment['ZOOGLASS_SERVICE_JAR'])
        self.assertEqual(sha256(b'default snapshot').hexdigest(), environment['ZOOGLASS_SERVICE_SHA256'])

    def test_invalid_override_fails_before_any_fixture_command(self):
        for path, pin in [('relative.jar', self.pin), (str(self.root/'missing.jar'), self.pin),
                          (str(self.jar), '0'*64), (str(self.jar), self.pin+'\n')]:
            with self.subTest(path=path, pin=pin), self.assertRaises(RuntimeError):
                self.run_main(['--service-jar', path, '--service-sha256', pin])
        self.assertEqual([], self.calls)

    def test_partial_or_non_node_override_is_rejected_before_any_command(self):
        for args in (['--node-client', '--service-jar', str(self.jar)],
                     ['--node-client', '--service-sha256', self.pin], self.override()):
            with self.subTest(args=args), patch.object(sys, 'argv', ['test-postgresql.py', *args]), \
                    self.assertRaises(SystemExit), patch('sys.stderr', new=io.StringIO()):
                runner.main()
        self.assertEqual([], self.calls)

    def test_changed_artifact_fails_after_running_and_removing_owned_fixture(self):
        self.change_after_run = True
        with self.assertRaisesRegex(RuntimeError, 'pinned SHA-256'):
            self.run_main(self.override())
        self.assertTrue(any(args[:2] == ['docker', 'rm'] for args, _ in self.calls))

    def test_uncertain_cleanup_cannot_return_a_successful_result(self):
        self.cleanup_fails = True
        with self.assertRaisesRegex(RuntimeError, 'Cleanup.*uncertain'):
            self.run_main(self.override())


if __name__ == '__main__': unittest.main()

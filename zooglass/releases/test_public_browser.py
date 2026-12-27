"""Public browser evidence must match the verified service downloads and every engine."""
from io import BytesIO
import json
from pathlib import Path
import tarfile
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import public_browser as browser
from compatibility_manifest import digest


class PublicBrowserTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.output = root / 'evidence'
        service = root / 'public'
        downloads = service / 'downloads'
        downloads.mkdir(parents=True)
        files = {}
        for name in browser.filenames('0.1.5'):
            path = downloads / name
            path.write_bytes(name.encode())
            files[name] = {'bytes': len(name), 'sha256': digest(path)}
        self.static = path
        self.admitted = SimpleNamespace(input_paths=(), summary={'format': 2, 'browser': {
            'manifestSha256': 'a'*64, 'files': files}})
        report = {'releaseId': 12, 'version': '0.1.5', 'sourceCommit': 'a'*40,
                  'files': {'downloads/zooglass-0.1.5.jar': 'b'*64}}
        self.service = self.enterContext(patch.object(browser, 'verify_service_report', return_value=report))
        self.install = self.enterContext(patch.object(browser, 'install'))
        self.web = self.enterContext(patch.object(browser, 'check_static', side_effect=self.static_checks))
        self.args = self.admitted, root / 'handoff', root / 'assets', 'c'*64, service, 'd'*64, self.output

    def static_checks(self, web, services, output, environment):
        self.assertEqual(web.getvalue(), b'zooglass-browser-0.1.5.zip')
        self.assertEqual(services['public'][0], self.static.parent / 'zooglass-0.1.5.jar')
        self.assertNotIn('ZOOGLASS_GITHUB_TOKEN', environment)
        for case, title in browser.CASES.items():
            log = ['TAP version 13', *[f'ok {i} - {engine}: {title}'
                                      for i, engine in enumerate(('chromium', 'firefox', 'webkit'), 1)],
                   '1..3', '# tests 3', '# pass 3', '# fail 0', '# cancelled 0', '# skipped 0', '# todo 0']
            (output / f'public-{case}.tap').write_text('\n'.join(log))

    def test_recheck_pinned_report_without_rerunning(self):
        pin = browser.qualify(*self.args)
        report = browser.verify_report(*self.args, pin)
        self.assertEqual(report['releaseId'], 12)
        self.assertFalse(report['releaseReady'])
        self.install.assert_called_once_with('0.1.5', b'zooglass-browser-0.1.5.tgz')
        self.web.assert_called_once()
        self.assertEqual(self.service.call_count, 3)
        self.service.return_value['releaseId'] += 1
        with self.assertRaisesRegex(ValueError, 'evidence differs'):
            browser.verify_report(*self.args, pin)

    def test_refuse_missing_or_skipped_browser(self):
        pin = browser.qualify(*self.args)
        path = self.output / 'public-browser-viewer.tap'
        path.write_text(path.read_text().replace('# skipped 0', '# skipped 1'))
        with self.assertRaisesRegex(ValueError, 'execute every'):
            browser.verify_report(*self.args, pin)
        path.unlink()
        with self.assertRaisesRegex(ValueError, 'Incomplete'):
            browser.verify_report(*self.args, pin)

    def test_changes_during_checks_leave_no_report(self):
        self.install.side_effect = lambda *_: self.static.write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError, 'pin'):
            browser.qualify(*self.args)
        self.assertFalse(self.output.exists())

    def test_verify_resolution_and_installed_bytes_before_execution(self):
        app = self.output
        package = app / 'node_modules/@zooglass/browser'
        package.mkdir(parents=True)
        output = BytesIO()
        with tarfile.open(fileobj=output, mode='w:gz') as archive:
            entry = tarfile.TarInfo('package/index.js')
            entry.size = 2
            archive.addfile(entry, BytesIO(b'ok'))
        raw = output.getvalue()
        record = browser.package_record('0.1.5', raw)
        lock = {'packages': {'': {'dependencies': {'@zooglass/browser': '0.1.5'}},
                             'node_modules/@zooglass/browser': record}}
        path = app / 'package-lock.json'
        path.write_text(json.dumps(lock))
        module = package / 'index.js'
        module.write_bytes(b'ok')
        browser.verify_install(app, '0.1.5', raw)
        module.write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError, 'Installed'):
            browser.verify_install(app, '0.1.5', raw)
        for key in ('integrity', 'resolved', 'version'):
            with patch.dict(record, {key: 'changed'}):
                path.write_text(json.dumps(lock))
                with self.assertRaisesRegex(ValueError, 'resolution'):
                    browser.verify_install(app, '0.1.5', raw)

    def test_install_failure_stops_browser_tests(self):
        self.install.side_effect = ValueError('bad install')
        with self.assertRaisesRegex(ValueError, 'bad install'):
            browser.qualify(*self.args)
        self.web.assert_not_called()
        self.assertFalse(self.output.exists())

    def test_reject_historical_release_and_overlapping_output(self):
        with self.assertRaisesRegex(ValueError, 'overlap'):
            browser.qualify(*self.args[:-1], self.static.parent / 'results')
        self.admitted.summary['format'] = 1
        with self.assertRaisesRegex(ValueError, 'browser release'):
            browser.qualify(*self.args)
        self.install.assert_not_called()


if __name__ == '__main__':
    unittest.main()

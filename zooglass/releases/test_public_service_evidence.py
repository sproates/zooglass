"""Retained public evidence rejects self-rehashed but semantically invalid reports."""
from copy import deepcopy
import json
from pathlib import Path
import unittest
from unittest.mock import patch

import public_service_evidence as evidence
from compatibility_manifest import digest, inventory
from qualification import CHECKS
import test_public_service as fixtures


class RetainedEvidenceTests(unittest.TestCase):
    prepare = fixtures.PublicServiceTests.prepare

    def setUp(self):
        fixtures.PublicServiceTests.setUp(self)
        self.enterContext(patch.object(evidence, 'verify_package', return_value={'fixture': True}))
        def smoke(package, admitted, logs):
            logs.mkdir()
            for name in CHECKS:
                (logs / (name + '.log')).write_text('Fixture execution output: ' + name)
            return [{'name': name, 'status': 'passed'} for name in CHECKS]
        self.smoke.side_effect = smoke
        self.report = fixtures.PublicServiceTests.verify(self)
        self.report_pin = digest(self.evidence / 'report.json')

    def verify(self):
        return evidence.verify_report(self.admitted, self.handoff, self.output, self.assets_pin,
                                      self.evidence, self.report_pin)

    def rewrite(self, report=None):
        report = report or self.report
        report['files'] = inventory(self.evidence, {'report.json'})
        (self.evidence / 'report.json').write_text(json.dumps(report))
        self.report_pin = digest(self.evidence / 'report.json')

    def test_complete_retained_evidence_reverifies_without_running_service(self):
        self.assertEqual(self.verify(), self.report)
        self.smoke.assert_called_once()  # Only the fixture producer, never the verifier.

    def test_changed_report_without_new_pin_fails(self):
        (self.evidence / 'report.json').write_text('{}')
        with self.assertRaisesRegex(ValueError, 'pin'):
            self.verify()

    def test_self_rehashed_incomplete_or_fixture_scope_is_refused(self):
        for key, value in (('status', 'fixture-passed'), ('format', True), ('checks', self.report['checks'][:-1]),
                           ('pending', []), ('scope', 'local-service'), ('version', '0.1.5'), ('releaseReady', True)):
            changed = deepcopy(self.report); changed[key] = value; self.rewrite(changed)
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.verify()

    def test_missing_or_extra_logs_are_not_qualified_by_rehashed_inventory(self):
        log = self.evidence / 'logs/orders.log'
        original = log.read_bytes(); log.unlink(); self.rewrite()
        with self.assertRaises(ValueError): self.verify()
        log.write_bytes(original)
        (self.evidence / 'logs/extra.log').write_text('unapproved output'); self.rewrite()
        with self.assertRaisesRegex(ValueError, 'inventory'): self.verify()

    def test_empty_log_is_rejected_even_with_matching_pin(self):
        (self.evidence / 'logs/orders.log').write_bytes(b''); self.rewrite()
        with self.assertRaisesRegex(ValueError, 'check output'): self.verify()

    def test_changed_download_and_extracted_package_cannot_be_reapproved_by_self_hashes(self):
        download = self.evidence / 'downloads/zooglass-0.1.4.jar'
        original = download.read_bytes(); download.write_bytes(b'changed'); self.rewrite()
        with self.assertRaisesRegex(ValueError, 'inventory'): self.verify()
        download.write_bytes(original)
        (self.evidence / 'package/manifest.json.asc').write_bytes(b'changed signature'); self.rewrite()
        with self.assertRaisesRegex(ValueError, 'frozen package'): self.verify()

    def test_remote_id_types_duplicates_and_sizes_are_strict(self):
        for kind in ('id-bool', 'duplicate', 'size-bool'):
            changed = deepcopy(self.report)
            entries = list(changed['assets'].values())
            if kind == 'id-bool': changed['releaseId'] = True
            elif kind == 'duplicate': entries[1]['id'] = entries[0]['id']
            else: entries[0]['size'] = True
            self.rewrite(changed)
            with self.subTest(kind=kind), self.assertRaises(ValueError): self.verify()

    def test_symlinks_and_unrecorded_empty_directories_are_rejected(self):
        (self.evidence / 'empty').mkdir()
        with self.assertRaisesRegex(ValueError, 'empty'): self.verify()
        (self.evidence / 'empty').rmdir()
        (self.evidence / 'alias').symlink_to(self.evidence / 'logs/orders.log')
        with self.assertRaisesRegex(ValueError, 'non-regular'): self.verify()


if __name__ == '__main__': unittest.main()

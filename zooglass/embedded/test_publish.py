"""Publication lifecycle refusal and crash recovery using fake Portal responses only."""
from hashlib import sha256
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from central import CentralError, staged_repository_url
from publish import Publication

ID = "28570f16-da32-4c14-bd2e-c1acc0782365"
OTHER_ID = "18570f16-da32-4c14-bd2e-c1acc0782365"
BUNDLE = b"frozen signed bundle"
BUNDLE_SHA = sha256(BUNDLE).hexdigest()
MANIFEST_SHA = "a" * 64


class PublicationTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.bundle = self.root / "bundle"
        self.bundle.mkdir()
        (self.bundle / "bundle.zip").write_bytes(BUNDLE)
        self.journal = self.root / "journal"
        self.manifest = {"coordinates": {"groupId": "io.zooglass", "artifactId": "zooglass-embedded", "version": "0.1.0"},
                         "bundleSha256": BUNDLE_SHA, "candidateManifestSha256": "b" * 64,
                         "payload": {"zooglass-embedded-0.1.0.jar": "c" * 64}, "dependencies": {"dependency.jar": "d" * 64}}
        verified = patch("publish.verify_bundle", return_value=self.manifest)
        self.verifier = verified.start()
        self.addCleanup(verified.stop)
        self.client = Mock()
        self.client.upload.return_value = ID
        self.publication = self.new_publication()
        self.client.status.return_value = {"deploymentId": ID, "deploymentName": self.publication.name,
                                          "deploymentState": "VALIDATED", "purls": ["pkg:maven/io.zooglass/zooglass-embedded@0.1.0"]}
        self.report = self.root / "staged-report.json"
        self.report_value = {"format": 1, "status": "passed", "phase": "staged", "repository": staged_repository_url(ID),
                             "deploymentId": ID, "bundleSha256": BUNDLE_SHA, "candidateManifestSha256": "b" * 64,
                             "payload": self.manifest["payload"], "consumerChecks": 11, "dependencies": self.manifest["dependencies"],
                             "preparationSha256": "e" * 64, "localFixture": False}
        self.report_pin = self.write_report(self.report_value)

    def new_publication(self):
        return Publication(self.bundle, MANIFEST_SHA, self.root / "public-keyring", "F" * 40, self.journal, client=self.client)

    def write_report(self, value):
        self.report.write_text(json.dumps(value), encoding="utf-8")
        return sha256(self.report.read_bytes()).hexdigest()

    def stage(self):
        return self.publication.stage(BUNDLE_SHA)

    def promote(self, **overrides):
        arguments = dict(approved_bundle_sha256=BUNDLE_SHA, approved_deployment_id=ID,
                         report=self.report, report_sha256=self.report_pin)
        arguments.update(overrides)
        return self.publication.promote(**arguments)

    def test_manual_stage_then_qualified_promotion_records_immutable_intent_and_result(self):
        result = self.stage()
        self.assertEqual({"deploymentId": ID, "bundleSha256": BUNDLE_SHA}, result)
        self.client.upload.assert_called_once_with(BUNDLE, "zooglass-embedded-0.1.0-" + BUNDLE_SHA)
        before = {path.name: path.read_bytes() for path in self.journal.iterdir()}
        self.assertEqual({"deploymentId": ID, "publicationRequested": True}, self.promote())
        self.client.publish.assert_called_once_with(ID)
        for name, value in before.items():
            self.assertEqual(value, (self.journal / name).read_bytes())
        intent = json.loads((self.journal / "promote.intent.json").read_text())
        self.assertEqual(self.report_pin, intent["stagedReportSha256"])
        self.assertEqual(BUNDLE_SHA, intent["bundleSha256"])
        self.assertEqual(ID, intent["deploymentId"])
        self.assertEqual(BUNDLE, (self.bundle / "bundle.zip").read_bytes())

    def test_upload_intent_is_durable_before_network_and_never_retried_after_timeout(self):
        def timeout(*_):
            self.assertTrue((self.journal / "stage.intent.json").is_file())
            raise CentralError("upload", "request failed", ambiguous=True)
        self.client.upload.side_effect = timeout
        with self.assertRaises(CentralError):
            self.stage()
        with self.assertRaisesRegex(ValueError, "already attempted"):
            self.new_publication().stage(BUNDLE_SHA)
        self.client.upload.assert_called_once()
        self.assertFalse((self.journal / "stage.result.json").exists())

    def test_lost_upload_response_can_be_manually_reconciled_without_upload_retry(self):
        self.client.upload.side_effect = CentralError("upload", "request failed", ambiguous=True)
        with self.assertRaises(CentralError):
            self.stage()
        self.assertEqual({"deploymentId": ID, "bundleSha256": BUNDLE_SHA, "reconciled": True}, self.publication.reconcile(ID))
        self.promote()
        self.client.upload.assert_called_once()
        self.client.publish.assert_called_once_with(ID)
        with self.assertRaisesRegex(ValueError, "already has"):
            self.publication.reconcile(ID)

    def test_reconciliation_rejects_wrong_deployment_identity(self):
        self.client.upload.side_effect = CentralError("upload", "request failed", ambiguous=True)
        with self.assertRaises(CentralError):
            self.stage()
        self.client.status.return_value["deploymentName"] = "another-release"
        with self.assertRaisesRegex(ValueError, "identity"):
            self.publication.reconcile(ID)
        self.assertFalse((self.journal / "stage.result.json").exists())

    def test_explicit_approval_hash_and_id_are_required(self):
        with self.assertRaisesRegex(ValueError, "Staging approval"):
            self.publication.stage("f" * 64)
        self.client.upload.assert_not_called()
        self.stage()
        for args in ({"approved_bundle_sha256": "f" * 64}, {"approved_deployment_id": OTHER_ID}):
            with self.assertRaisesRegex(ValueError, "approval"):
                self.promote(**args)
        self.client.publish.assert_not_called()
        self.client.status.assert_not_called()

    def test_changed_bundle_after_construction_is_not_uploaded(self):
        (self.bundle / "bundle.zip").write_bytes(b"replacement")
        with self.assertRaisesRegex(ValueError, "changed after verification"):
            self.stage()
        self.client.upload.assert_not_called()

    def test_candidate_signature_verification_failure_stops_before_any_remote_request(self):
        self.verifier.side_effect = ValueError("Signature does not match pinned key")
        with self.assertRaisesRegex(ValueError, "Signature"):
            self.new_publication()
        self.assertEqual([], self.client.mock_calls)

    def test_promotion_refuses_unverified_wrong_or_local_fixture_report(self):
        self.stage()
        with self.assertRaisesRegex(ValueError, "approved hash"):
            self.promote(report_sha256="f" * 64)
        for field, value in (("deploymentId", OTHER_ID), ("bundleSha256", "f" * 64),
                             ("repository", "https://central.sonatype.com/api/v1/publisher/deployments/download"),
                             ("candidateManifestSha256", "f" * 64), ("consumerChecks", 9),
                             ("payload", {}), ("dependencies", {}), ("localFixture", True),
                             ("status", "fixture-passed")):
            with self.subTest(field=field):
                pin = self.write_report({**self.report_value, field: value})
                with self.assertRaises(ValueError):
                    self.promote(report_sha256=pin)
        self.client.publish.assert_not_called()
        self.client.status.assert_not_called()

    def test_post_publication_status_retains_empty_portal_coordinates(self):
        self.stage()
        self.promote()
        for state in ("PUBLISHING", "PUBLISHED"):
            with self.subTest(state=state):
                self.client.status.return_value.update(deploymentState=state, purls=[])
                result = self.publication.status()
                self.assertEqual(state, result["deploymentState"])
                self.assertEqual([], result["purls"])
        self.client.publish.assert_called_once_with(ID)
        self.assertEqual(2, sum(json.loads(path.read_text())["purls"] == []
                                for path in self.journal.glob("status-*.json")))

    def test_empty_coordinates_do_not_allow_promotion(self):
        self.stage()
        self.client.status.return_value["purls"] = []
        for state in ("VALIDATED", "PUBLISHING", "PUBLISHED"):
            with self.subTest(state=state):
                self.client.status.return_value["deploymentState"] = state
                message = "coordinates" if state == "VALIDATED" else "Only a validated"
                with self.assertRaisesRegex(ValueError, message):
                    self.promote()
        self.client.publish.assert_not_called()
        self.assertFalse((self.journal / "promote.intent.json").exists())

    def test_wrong_coordinates_remain_rejected_in_every_state(self):
        self.stage()
        for state in ("PENDING", "VALIDATING", "VALIDATED", "PUBLISHING", "PUBLISHED", "FAILED"):
            for purls in (["pkg:maven/io.zooglass/zooglass-embedded@0.2.0"],
                          ["pkg:maven/io.zooglass/zooglass-embedded@0.1.0", "pkg:maven/other/artifact@1"]):
                with self.subTest(state=state, purls=purls):
                    self.client.status.return_value.update(deploymentState=state, purls=purls)
                    with self.assertRaisesRegex(ValueError, "coordinates"):
                        self.publication.status()
            if state not in ("PUBLISHING", "PUBLISHED"):
                self.client.status.return_value["purls"] = []
                with self.assertRaisesRegex(ValueError, "coordinates"):
                    self.publication.status()
        self.client.publish.assert_not_called()

    def test_only_validated_state_can_be_promoted(self):
        self.stage()
        for state in ("PENDING", "VALIDATING", "FAILED", "PUBLISHING", "PUBLISHED"):
            self.client.status.return_value["deploymentState"] = state
            with self.assertRaisesRegex(ValueError, "Only a validated"):
                self.promote()
        self.client.publish.assert_not_called()
        self.assertFalse((self.journal / "promote.intent.json").exists())

    def test_unexpected_coordinates_or_deployment_name_block_promotion(self):
        self.stage()
        for field, value in (("deploymentName", "another-candidate"), ("deploymentId", OTHER_ID),
                             ("purls", ["pkg:maven/io.zooglass/zooglass-embedded@0.2.0"])):
            original = self.client.status.return_value.copy()
            self.client.status.return_value[field] = value
            with self.assertRaises(ValueError):
                self.promote()
            self.client.status.return_value = original
        self.client.publish.assert_not_called()

    def test_ambiguous_promotion_cannot_repeat_or_drop_but_status_remains_available(self):
        self.stage()
        self.client.publish.side_effect = CentralError("publish", "request failed", ambiguous=True)
        with self.assertRaises(CentralError):
            self.promote()
        with self.assertRaisesRegex(ValueError, "already attempted"):
            self.promote()
        with self.assertRaisesRegex(ValueError, "already attempted"):
            self.publication.drop()
        self.client.status.return_value["deploymentState"] = "PUBLISHED"
        self.assertEqual("PUBLISHED", self.publication.status()["deploymentState"])
        self.client.publish.assert_called_once()
        self.client.drop.assert_not_called()

    def test_drop_only_unpublished_validated_or_failed_and_never_repeats(self):
        self.stage()
        for state in ("PENDING", "VALIDATING", "PUBLISHING", "PUBLISHED"):
            self.client.status.return_value["deploymentState"] = state
            with self.assertRaisesRegex(ValueError, "Only a validated or failed"):
                self.publication.drop()
        self.client.status.return_value["deploymentState"] = "FAILED"
        self.assertEqual({"deploymentId": ID, "dropRequested": True}, self.publication.drop())
        with self.assertRaisesRegex(ValueError, "already attempted"):
            self.publication.drop()
        with self.assertRaisesRegex(ValueError, "already attempted"):
            self.promote()
        self.client.drop.assert_called_once_with(ID)

    def test_result_write_failure_preserves_mutation_intent_and_blocks_retry(self):
        self.stage()
        from publish import _write_new
        def fail_result(path, value):
            if path.name == "promote.result.json":
                raise OSError("disk full")
            _write_new(path, value)
        with patch("publish._write_new", side_effect=fail_result):
            with self.assertRaises(OSError):
                self.promote()
        with self.assertRaisesRegex(ValueError, "already attempted"):
            self.promote()
        self.client.publish.assert_called_once()

    def test_journal_separation_existing_identity_and_exclusive_lock_are_enforced(self):
        for directory in (self.bundle / "journal", self.root):
            with self.assertRaisesRegex(ValueError, "separate"):
                Publication(self.bundle, MANIFEST_SHA, self.root / "keys", "F" * 40, directory, client=self.client)
        self.stage()
        (self.journal / ".lock").write_text("existing command")
        with self.assertRaisesRegex(ValueError, "locked"):
            self.publication.status()
        (self.journal / ".lock").unlink()
        (self.journal / "release.json").write_text("{}")
        with self.assertRaisesRegex(ValueError, "different signed release"):
            self.publication.status()
        self.client.status.assert_not_called()


if __name__ == "__main__":
    unittest.main()

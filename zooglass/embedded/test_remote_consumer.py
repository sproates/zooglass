"""Offline refusal controls. No Maven, compilation, downloads or key generation."""
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from prepare_remote_consumer import check_resolution, settings_xml
from remote_consumer import report_identity, verify_remote_report
from remote_repository import ReleaseGateway
from prepare_publication_rehearsal import validate_destination


class RemoteEvidenceTest(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.bundle = {"bundleSha256": "a" * 64, "candidateManifestSha256": "b" * 64,
                       "payload": {"library.jar": "c" * 64}, "dependencies": {"external.jar": "d" * 64}}
        self.deployment = "12345678-1234-4234-8234-123456789012"
        self.report = report_identity(self.bundle, self.deployment, "staged")
        self.report.update(dependencies=self.bundle["dependencies"], preparationSha256="e" * 64)

    def write_report(self, report):
        path = self.root / "report.json"
        path.write_text(json.dumps(report))
        return path, sha256(path.read_bytes()).hexdigest()

    def test_rehearsal_rejects_output_inside_or_above_inputs_without_mutation(self):
        protected = self.root / "candidate"
        protected.mkdir()
        original = self.root / "candidate/original"
        original.write_bytes(b"retained evidence")
        for output in [protected / "rehearsal", protected, self.root]:
            with self.subTest(output=output), self.assertRaises(ValueError):
                validate_destination(output, [protected])
        self.assertEqual(list(protected.iterdir()), [original])
        self.assertEqual(original.read_bytes(), b"retained evidence")
        validate_destination(self.root / "separate", [protected])
        self.assertFalse((self.root / "separate").exists())

    def test_exact_deployment_report_is_accepted(self):
        path, pin = self.write_report(self.report)
        self.assertEqual(verify_remote_report(path, pin, self.bundle, self.deployment, "staged"), self.report)

    def test_rewritten_report_cannot_use_original_pin(self):
        path, pin = self.write_report(self.report)
        changed = deepcopy(self.report)
        changed["consumerChecks"] = 0
        self.write_report(changed)
        with self.assertRaisesRegex(ValueError, "approved hash"):
            verify_remote_report(path, pin, self.bundle, self.deployment, "staged")

    def test_wrong_source_identity_or_outcome_is_refused_even_with_pin(self):
        for key, value in [("status", "failed"), ("bundleSha256", "f" * 64), ("deploymentId", None),
                           ("candidateManifestSha256", "f" * 64), ("consumerChecks", 0),
                           ("repository", "https://central.sonatype.com/api/v1/publisher/deployments/download"),
                           ("payload", {}), ("dependencies", {}), ("preparationSha256", ""),
                           ("phase", "published"), ("localFixture", True)]:
            with self.subTest(key=key):
                changed = deepcopy(self.report)
                changed[key] = value
                path, pin = self.write_report(changed)
                with self.assertRaises(ValueError):
                    verify_remote_report(path, pin, self.bundle, self.deployment, "staged")

    def test_fixture_report_cannot_approve_real_release(self):
        changed = deepcopy(self.report)
        changed.update(status="fixture-passed", localFixture=True, repository="http://127.0.0.1:1234")
        path, pin = self.write_report(changed)
        with self.assertRaises(ValueError):
            verify_remote_report(path, pin, self.bundle, self.deployment, "staged")

    def test_public_report_has_no_staged_endpoint_or_deployment(self):
        report = report_identity(self.bundle, None, "published")
        report.update(dependencies=self.bundle["dependencies"], preparationSha256="e" * 64)
        path, pin = self.write_report(report)
        verify_remote_report(path, pin, self.bundle, None, "published")
        with self.assertRaises(ValueError):
            verify_remote_report(path, pin, self.bundle, self.deployment, "staged")

    def test_settings_never_include_publisher_credentials(self):
        with patch.dict("os.environ", {"ZOOGLASS_CENTRAL_TOKEN": "secret"}):
            settings = settings_xml("http://127.0.0.1:1234")
        self.assertNotIn("secret", settings)
        self.assertNotIn("Authorization", settings)
        self.assertNotIn("TOKEN", settings)

    def test_gateway_forwards_only_exact_paths_and_checks_every_response(self):
        with patch("builtins.print"):
            gateway = ReleaseGateway({"a.jar": b"expected"}, lambda name: b"expected")
            self.assertEqual(gateway.read("/a.jar"), (200, b"expected"))
            for path in ["/../a.jar", "/a.jar?token=x", "/", "/other.jar"]:
                self.assertEqual(gateway.read(path), (404, b""))
            gateway.download = lambda name: b"changed"
            self.assertEqual(gateway.read("/a.jar"), (502, b""))

    def test_gateway_redacts_transport_failure(self):
        def broken(name):
            raise ValueError("secret credential")
        gateway = ReleaseGateway({"a.jar": b"expected"}, broken)
        self.assertEqual(gateway.read("/a.jar"), (502, b""))
        self.assertEqual(gateway.fetched, set())

    def test_same_bytes_from_wrong_maven_repository_are_refused(self):
        candidate = self.root / "candidate/payload"
        candidate.mkdir(parents=True)
        repository = self.root / "repository"
        location = repository / "io/zooglass/zooglass-embedded/0.1.0"
        location.mkdir(parents=True)
        names = ["zooglass-embedded-0.1.0.jar", "zooglass-embedded-0.1.0.pom"]
        for name in names:
            (candidate / name).write_bytes(b"same reviewed bytes")
            (location / name).write_bytes(b"same reviewed bytes")
        markers = location / "_remote.repositories"
        markers.write_text("\n".join(name + ">central=" for name in names))
        with self.assertRaisesRegex(ValueError, "specific release source"):
            check_resolution(repository, "0.1.0", candidate.parent)
        markers.write_text("\n".join(name + ">release-source=" for name in names))
        check_resolution(repository, "0.1.0", candidate.parent)
        (location / names[0]).write_bytes(b"different binary")
        with self.assertRaisesRegex(ValueError, "differs"):
            check_resolution(repository, "0.1.0", candidate.parent)


if __name__ == "__main__":
    unittest.main(verbosity=2)

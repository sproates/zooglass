"""Offline refusal controls. No Maven, compilation, downloads or key generation."""
from copy import deepcopy
from hashlib import sha256
import json
import os
import subprocess
from contextlib import nullcontext
from types import SimpleNamespace
from zipfile import ZipFile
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


class ConsumerCredentialBoundaryTests(unittest.TestCase):
    def setUp(self):
        import prepare_remote_consumer as preparation
        import remote_consumer as verification
        self.preparation, self.verification = preparation, verification
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.candidate, self.bundle = self.root / 'candidate', self.root / 'bundle'
        (self.candidate / 'proof/lib').mkdir(parents=True)
        (self.candidate / 'manifest.json').write_text('{}')
        self.bundle.mkdir()
        self.payload = {'io/zooglass/zooglass-embedded/0.1.4/zooglass-embedded-0.1.4.jar': b'fixture jar',
                        'io/zooglass/zooglass-embedded/0.1.4/zooglass-embedded-0.1.4.pom': b'fixture pom'}
        with ZipFile(self.bundle / 'bundle.zip', 'w') as archive:
            for name, data in self.payload.items(): archive.writestr(name, data)
        self.manifest = {'candidateManifestSha256': preparation.digest(self.candidate / 'manifest.json'),
                         'bundleSha256': 'a' * 64, 'payload': {}, 'dependencies': {}}
        current = {'coordinates': {'version': '0.1.4'}, 'dependencies': {}}
        for module in (preparation, verification):
            self.enterContext(patch.object(module, 'verify_candidate', return_value=current))
            self.enterContext(patch.object(module, 'verify_bundle', return_value=self.manifest))
        self.tokens = {'ZOOGLASS_CENTRAL_TOKEN': 'fixture_central', 'ZOOGLASS_GITHUB_TOKEN': 'fixture_github'}
        self.enterContext(patch.dict(os.environ, self.tokens))

    def assert_sanitized(self, options):
        environment = options.get('env', os.environ)
        for name, token in self.tokens.items():
            self.assertFalse(name in environment, name + " reached a verification child")
            self.assertEqual(os.environ[name], token)

    def test_remote_preparation_maven_child_cannot_inherit_either_token(self):
        client = SimpleNamespace(download_public=lambda name: self.payload[name])
        gateway = SimpleNamespace(fetched=set(self.payload))
        def run(command, **options):
            self.assert_sanitized(options)
            self.assertIn('org.apache.maven.plugins:maven-dependency-plugin:3.9.0:copy-dependencies', command)
            raise RuntimeError('Stopped before Maven execution')
        with patch.object(self.preparation, 'maven_gateway', return_value=nullcontext(('http://127.0.0.1:1234', gateway))), \
                patch.object(self.preparation.subprocess, 'run', side_effect=run):
            with self.assertRaisesRegex(RuntimeError, 'Stopped before Maven'):
                self.preparation.prepare_remote(self.candidate, self.bundle, 'b' * 64, self.root / 'public.asc',
                    'C' * 40, self.root / 'prepared', 'published', client=client)

    def test_remote_verifier_child_and_its_java_descendants_have_neither_token(self):
        prepared = self.root / 'prepared'
        (prepared / 'proof/lib').mkdir(parents=True)
        for name, data in self.payload.items():
            path = prepared / 'downloads' / name
            path.parent.mkdir(parents=True, exist_ok=True); path.write_bytes(data)
        manifest = {'format': 1, 'phase': 'published', 'deploymentId': None,
                    'repository': self.verification.PUBLIC_REPOSITORY, 'localFixture': False,
                    'bundleSha256': 'a' * 64, 'files': self.verification.inventory(prepared)}
        (prepared / 'manifest.json').write_text(json.dumps(manifest))
        def run(command, **options):
            self.assert_sanitized(options)
            self.assertTrue(command[1].endswith('/verify.py'))
            return subprocess.CompletedProcess(command, 0)
        with patch.object(self.verification.subprocess, 'run', side_effect=run):
            result = self.verification.verify_remote(self.candidate, self.bundle, 'b' * 64,
                self.root / 'public.asc', 'C' * 40, prepared, self.preparation.digest(prepared / 'manifest.json'))
        self.assertEqual(result['status'], 'passed')

    def test_source_identity_git_child_has_neither_token(self):
        import release
        def output(command, **options):
            self.assert_sanitized(options)
            self.assertEqual(command[0], 'git')
            return 'fixture-commit\n'
        with patch.object(release.subprocess, 'check_output', side_effect=output):
            self.assertEqual(release.git('rev-parse', 'HEAD'), 'fixture-commit')


if __name__ == "__main__":
    unittest.main(verbosity=2)

#!/usr/bin/env python3
"""Exercise prepared compatibility evidence and refusal boundaries without compiling or building."""
from copy import deepcopy
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from compatibility import api_inventory, compare_api, run_probe, validate_api_inventory, verify_compatibility
from compatibility_manifest import verify_baseline, verify_preparation
from coordinates import artifact_name
from published_baselines import published_baseline


ROOT = Path(__file__).resolve().parent
CANDIDATE = Path(os.environ.get("ZOOGLASS_RELEASE_CANDIDATE", ROOT / "target/release-candidate/first"))
PREPARED = Path(os.environ.get("ZOOGLASS_COMPATIBILITY_PREPARED", ROOT / "target/compatibility"))


def digest(path):
    return sha256(Path(path).read_bytes()).hexdigest()


def inventory(directory):
    return {path.relative_to(directory).as_posix(): digest(path)
            for path in sorted(directory.rglob("*")) if path.is_file()}


def api_fixture():
    return {"format": 1, "namespace": "io.zooglass.embedded", "classes": {
        "io.zooglass.embedded.EmbeddedRuntime": [
            "public final class io.zooglass.embedded.EmbeddedRuntime implements java.lang.AutoCloseable {",
            "public void close();", "descriptor: ()V"],
        "io.zooglass.embedded.EmbeddedOptions$Storage": [
            "public final class io.zooglass.embedded.EmbeddedOptions$Storage extends java.lang.Enum<io.zooglass.embedded.EmbeddedOptions$Storage> {",
            "public static final io.zooglass.embedded.EmbeddedOptions$Storage MEMORY;",
            "descriptor: Lio/zooglass/embedded/EmbeddedOptions$Storage;",
            "public static final io.zooglass.embedded.EmbeddedOptions$Storage SQLITE;",
            "descriptor: Lio/zooglass/embedded/EmbeddedOptions$Storage;"]}}


class ApiPolicyTest(unittest.TestCase):
    def test_unchanged_supported_signatures_are_accepted(self):
        baseline = api_fixture()
        validate_api_inventory(baseline)
        compare_api(baseline, deepcopy(baseline))

    def test_removed_member_and_added_enum_constant_require_classification(self):
        for change in ["removed-member", "added-enum", "reordered-enum"]:
            with self.subTest(change=change):
                baseline = api_fixture()
                candidate = deepcopy(baseline)
                if change == "removed-member":
                    candidate["classes"]["io.zooglass.embedded.EmbeddedRuntime"] = candidate["classes"]["io.zooglass.embedded.EmbeddedRuntime"][:1]
                else:
                    lines = candidate["classes"]["io.zooglass.embedded.EmbeddedOptions$Storage"]
                    if change == "added-enum":
                        lines.extend(["public static final io.zooglass.embedded.EmbeddedOptions$Storage POSTGRES;",
                                      "descriptor: Lio/zooglass/embedded/EmbeddedOptions$Storage;"])
                    else:
                        lines[1:5] = lines[3:5] + lines[1:3]
                with self.assertRaises(ValueError):
                    compare_api(baseline, candidate)

    def test_internal_framework_or_json_type_cannot_enter_supported_signatures(self):
        for java_type, descriptor in [
                ("io.zooglass.runtime.ViewCoordinator", "Lio/zooglass/runtime/ViewCoordinator;"),
                ("org.springframework.context.ApplicationContext", "Lorg/springframework/context/ApplicationContext;"),
                ("tools.jackson.databind.JsonNode", "Ltools/jackson/databind/JsonNode;"),
                ("com.fasterxml.jackson.databind.JsonNode", "Lcom/fasterxml/jackson/databind/JsonNode;")]:
            with self.subTest(java_type=java_type):
                candidate = api_fixture()
                candidate["classes"]["io.zooglass.embedded.EmbeddedRuntime"].extend([
                    "public " + java_type + " internals();", "descriptor: ()" + descriptor])
                with self.assertRaises(ValueError):
                    validate_api_inventory(candidate)

    def test_external_generic_throw_and_unlisted_embedded_types_fail_closed(self):
        for declaration, descriptor in [
                ("public java.util.List<org.example.External> values();", "descriptor: ()Ljava/util/List;"),
                ("public void close() throws org.example.ExternalFailure;", "descriptor: ()V"),
                ("public io.zooglass.embedded.Unsupported value();", "descriptor: ()Lio/zooglass/embedded/Unsupported;")]:
            with self.subTest(declaration=declaration):
                candidate = api_fixture()
                candidate["classes"]["io.zooglass.embedded.EmbeddedRuntime"].extend([declaration, descriptor])
                with self.assertRaises(ValueError):
                    validate_api_inventory(candidate)

    def test_quoted_constant_text_is_data_not_an_exposed_type(self):
        candidate = api_fixture()
        candidate["classes"]["io.zooglass.embedded.EmbeddedRuntime"].extend([
            'public static final java.lang.String HELP = "org.example.External io.zooglass.runtime.Hidden";',
            "descriptor: Ljava/lang/String;"])
        validate_api_inventory(candidate)
        compare_api(candidate, deepcopy(candidate))

    def test_false_malformed_or_wrong_mode_consumer_report_is_not_success(self):
        correct = {"mode": "reopen", "assertionsPassed": True, "baselineVersion": 7, "finalVersion": 13}
        invalid = ["not JSON", json.dumps({**correct, "assertionsPassed": False}),
                   json.dumps({**correct, "finalVersion": 7}), json.dumps({**correct, "mode": "create"}),
                   json.dumps({"assertionsPassed": True})]
        for output in invalid:
            with self.subTest(output=output), patch("compatibility.subprocess.run", return_value=
                    subprocess.CompletedProcess([], 0, output, "")), self.assertRaises(ValueError):
                run_probe(Path("classes"), Path("libraries"), Path("store.sqlite"), "reopen")
        with patch("compatibility.subprocess.run", return_value=
                subprocess.CompletedProcess([], 1, json.dumps(correct), "process failed")), self.assertRaises(ValueError):
            run_probe(Path("classes"), Path("libraries"), Path("store.sqlite"), "reopen")


class OutputPolicyTest(unittest.TestCase):
    def test_only_reviewed_output_additions_on_the_published_predecessor(self):
        records = ROOT / 'coordinated-baselines'
        pin = json.loads((records / '0.1.5.json').read_text())['baselineManifestSha256']
        older = json.loads((records / '0.1.4.json').read_text())['baselineManifestSha256']
        additions = json.loads((ROOT / 'output-api.json').read_text())
        runtime = 'io.zooglass.embedded.EmbeddedRuntime'
        baseline = api_fixture()
        options = 'io.zooglass.embedded.EmbeddedOptions'
        baseline['classes'][options] = ['public final class ' + options + ' {']
        candidate = deepcopy(baseline)
        candidate['classes'][runtime].extend(additions.pop(runtime))
        candidate['classes'].update(additions)

        def check(value, predecessor=pin, version='0.1.6'):
            return compare_api(baseline, value, baseline_sha256=predecessor, candidate_version=version)

        self.assertIn('classified 0.1.5-to-0.1.6', check(candidate))
        for other, version in [('0' * 64, '0.1.6'), (older, '0.1.6'), (older, '0.1.5'), (pin, '0.1.7')]:
            with self.assertRaises(ValueError):
                check(candidate, other, version)
        for name in [runtime, *additions]:
            changed = deepcopy(candidate)
            changed['classes'][name].pop()
            with self.assertRaises(ValueError):
                check(changed)
        for change in ['extra', 'removed']:
            changed = deepcopy(candidate)
            members = changed['classes'][runtime]
            if change == 'extra':
                members.extend(['public void skip();', 'descriptor: ()V'])
            else:
                del members[1:3]
            with self.assertRaises(ValueError):
                check(changed)


class RegistrationPolicyTest(unittest.TestCase):
    # Independent expected javap output for the reviewed public enum.
    ENUM = '''public final class io.zooglass.embedded.ViewRegistrationResult extends java.lang.Enum<io.zooglass.embedded.ViewRegistrationResult> {
public static final io.zooglass.embedded.ViewRegistrationResult REGISTERED;
descriptor: Lio/zooglass/embedded/ViewRegistrationResult;
public static final io.zooglass.embedded.ViewRegistrationResult UNCHANGED;
descriptor: Lio/zooglass/embedded/ViewRegistrationResult;
public static final io.zooglass.embedded.ViewRegistrationResult CONFLICT;
descriptor: Lio/zooglass/embedded/ViewRegistrationResult;
public static io.zooglass.embedded.ViewRegistrationResult[] values();
descriptor: ()[Lio/zooglass/embedded/ViewRegistrationResult;
public static io.zooglass.embedded.ViewRegistrationResult valueOf(java.lang.String);
descriptor: (Ljava/lang/String;)Lio/zooglass/embedded/ViewRegistrationResult;'''.splitlines()
    PIN = 'cc135a509e88b13e0130ed348fee9e9e5538f6db9512918ad0c53dcba3865a5d'
    RUNTIME = 'io.zooglass.embedded.EmbeddedRuntime'
    RESULT = 'io.zooglass.embedded.ViewRegistrationResult'

    def candidate_api(self):
        candidate = deepcopy(api_fixture())
        candidate['classes'][self.RUNTIME].extend([
            'public io.zooglass.embedded.ViewRegistrationResult registerView(java.lang.String);',
            'descriptor: (Ljava/lang/String;)Lio/zooglass/embedded/ViewRegistrationResult;',
        ])
        candidate['classes'][self.RESULT] = list(self.ENUM)
        return candidate

    def compare(self, candidate, pin=PIN, version='0.1.3'):
        return compare_api(api_fixture(), candidate, baseline_sha256=pin, candidate_version=version)

    def test_exact_classified_addition_is_accepted_without_mutating_inventories(self):
        candidate = self.candidate_api()
        before = deepcopy(candidate)
        self.assertIn('classified 0.1.2-to-0.1.3', self.compare(candidate))
        self.assertEqual(candidate, before)

    def test_wrong_or_absent_baseline_pin_and_other_versions_cannot_enable_classification(self):
        for pin in (None, '', '0' * 64):
            with self.subTest(pin=pin), self.assertRaises(ValueError):
                self.compare(self.candidate_api(), pin=pin)
        for version in (None, '0.1.2', '0.1.4', '0.2.0', '0.1.3-SNAPSHOT'):
            with self.subTest(version=version), self.assertRaises(ValueError):
                self.compare(self.candidate_api(), version=version)
        with self.assertRaises(ValueError):
            compare_api(api_fixture(), self.candidate_api())

    def test_enum_changes_are_not_hidden_by_the_classified_name(self):
        for change in ('header', 'constant', 'order', 'descriptor', 'extra-method', 'missing-method'):
            candidate = self.candidate_api()
            lines = candidate['classes'][self.RESULT]
            if change == 'header':
                lines[0] = lines[0].replace('final ', '')
            elif change == 'constant':
                lines[1] = lines[1].replace('REGISTERED', 'OTHER')
            elif change == 'order':
                lines[1:5] = lines[3:5] + lines[1:3]
            elif change == 'descriptor':
                lines[8] = 'descriptor: ()Ljava/lang/String;'
            elif change == 'extra-method':
                lines.extend(['public void extra();', 'descriptor: ()V'])
            else:
                del lines[-2:]
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.compare(candidate)

    def test_registration_cannot_hide_other_api_changes(self):
        for change in ('descriptor', 'duplicate', 'removed-old', 'changed-old', 'extra-method', 'extra-class', 'missing-enum'):
            candidate = self.candidate_api()
            lines = candidate['classes'][self.RUNTIME]
            if change == 'descriptor':
                lines[-1] = 'descriptor: (Ljava/lang/Object;)Lio/zooglass/embedded/ViewRegistrationResult;'
            elif change == 'duplicate':
                lines.extend(lines[-2:])
            elif change == 'removed-old':
                del lines[1:3]
            elif change == 'changed-old':
                lines[1] = 'public void close() throws java.lang.Exception;'
            elif change == 'extra-method':
                lines.extend(['public void extra();', 'descriptor: ()V'])
            elif change == 'extra-class':
                candidate['classes']['io.zooglass.embedded.Extra'] = ['public class io.zooglass.embedded.Extra {']
            else:
                del candidate['classes'][self.RESULT]
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.compare(candidate)

    def test_published_provenance_requires_release_pin_and_matching_identity(self):
        previous = {'coordinates': {'groupId': 'io.zooglass', 'artifactId': 'zooglass-embedded', 'version': '0.1.2'},
                    'source': {'commit': '101f223b2e93a73e93cff1bcddd71f031cc795cc'}}
        self.assertTrue(published_baseline(previous, self.PIN))
        self.assertFalse(published_baseline(previous, '0' * 64))
        for field in ('source', 'coordinates'):
            altered = deepcopy(previous)
            if field == 'source':
                altered[field]['commit'] = '0' * 40
            else:
                altered[field]['version'] = '0.1.1'
            with self.subTest(field=field), self.assertRaises(ValueError):
                published_baseline(altered, self.PIN)

    def test_release_verifier_keeps_dependency_gate_and_both_consumers(self):
        from contextlib import ExitStack
        previous = {'coordinates': {'groupId': 'io.zooglass', 'artifactId': 'zooglass-embedded', 'version': '0.1.2'},
                    'source': {'commit': '101f223b2e93a73e93cff1bcddd71f031cc795cc'},
                    'dependencies': {'dependency.jar': 'old'}, 'payload': {'old.jar': 'old'}}
        for changed_dependency in (False, True):
            with self.subTest(changed_dependency=changed_dependency), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                candidate, prepared = root / 'candidate', root / 'prepared'
                candidate.mkdir()
                candidate.joinpath('manifest.json').write_text('{}')
                baseline = prepared / 'baseline'
                baseline.joinpath('stores').mkdir(parents=True)
                baseline.joinpath('stores/state.sqlite').write_bytes(b'fixture store')
                baseline.joinpath('api.json').write_text(json.dumps(api_fixture()))
                prepared.joinpath('candidate-api.json').write_text(json.dumps(self.candidate_api()))
                current = deepcopy(previous)
                current['coordinates']['version'] = '0.1.3'
                current['source']['commit'] = 'new-source'
                current['tools'] = {'javac': 'javac 25'}
                if changed_dependency:
                    current['dependencies']['dependency.jar'] = 'new'
                with ExitStack() as stack:
                    stack.enter_context(patch('compatibility.verify_candidate', return_value=current))
                    stack.enter_context(patch('compatibility.check_runtime_tools', return_value='java 25'))
                    stack.enter_context(patch('compatibility.verify_baseline', return_value=({}, previous)))
                    stack.enter_context(patch('compatibility.verify_preparation', return_value={'compiler': 'javac 25'}))
                    stack.enter_context(patch('compatibility.api_inventory', side_effect=[self.candidate_api(), api_fixture()]))
                    probe = stack.enter_context(patch('compatibility.run_probe', return_value={'assertionsPassed': True}))
                    if changed_dependency:
                        with self.assertRaisesRegex(ValueError, 'Dependency bytes changed'):
                            verify_compatibility(candidate, prepared, self.PIN, 'prepared-pin')
                        probe.assert_not_called()
                    else:
                        report = verify_compatibility(candidate, prepared, self.PIN, 'prepared-pin')
                        self.assertTrue(report['publishedReleaseCompatibility'])
                        self.assertEqual(report['qualification'], 'published-release-baseline')
                        self.assertEqual(probe.call_count, 2)
                        self.assertEqual([call.args[0] for call in probe.call_args_list],
                                         [baseline / 'classes', prepared / 'recompiled'])
                        for call in probe.call_args_list:
                            self.assertEqual(call.args[1], candidate / 'proof/lib')
                            self.assertNotEqual(call.args[2], baseline / 'stores/state.sqlite')


class PreparedCompatibilityTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not CANDIDATE.is_dir() or not PREPARED.is_dir():
            raise RuntimeError("Explicitly prepare the release candidate and compatibility baseline before testing")
        reference_path = Path(os.environ.get("ZOOGLASS_COMPATIBILITY_REFERENCE", str(PREPARED) + "-reference.json"))
        reference = json.loads(reference_path.read_text(encoding="utf-8")) if reference_path.is_file() else {}
        cls.pin = os.environ.get("ZOOGLASS_COMPATIBILITY_BASELINE_SHA256", reference.get("baselineManifestSha256"))
        cls.prepared_pin = os.environ.get("ZOOGLASS_COMPATIBILITY_PREPARED_SHA256", reference.get("preparedManifestSha256"))
        if cls.pin is None or cls.prepared_pin is None:
            raise RuntimeError("Supply the external compatibility reference or both independently retained SHA-256 pins")
        cls.candidate_hash = digest(CANDIDATE / "manifest.json")

    def test_frozen_binary_and_recompiled_source_run_against_candidate_without_changing_evidence(self):
        before = inventory(PREPARED)
        run = subprocess.run
        commands = []
        def prepared_tools_only(command, *args, **kwargs):
            executable = Path(command[0]).name
            self.assertIn(executable, {"git", "java", "javap"}, command)
            commands.append([str(part) for part in command])
            return run(command, *args, **kwargs)
        with patch("subprocess.run", side_effect=prepared_tools_only):
            report = verify_compatibility(CANDIDATE, PREPARED, self.pin, self.prepared_pin)
        self.assertEqual(report["status"], "passed")
        baseline = json.loads((PREPARED / "baseline/candidate.json").read_text())
        self.assertEqual(report["publishedReleaseCompatibility"], published_baseline(baseline, self.pin))
        self.assertEqual(report["baselineManifestSha256"], self.pin)
        self.assertEqual(report["candidateManifestSha256"], self.candidate_hash)
        self.assertEqual(report["preparedManifestSha256"], self.prepared_pin)
        expected = {"mode": "reopen", "assertionsPassed": True, "baselineVersion": 7, "finalVersion": 13}
        self.assertEqual(report["results"], {"binary": expected, "source": expected})
        self.assertEqual(inventory(PREPARED), before, "Verification mutated frozen inputs, compiled consumers or the baseline store")
        launches = [command for command in commands if "example.CompatibilityProbe" in command]
        self.assertEqual(len(launches), 2)
        self.assertIn(str(PREPARED / "baseline/classes"), launches[0][launches[0].index("-cp") + 1])
        self.assertIn(str(PREPARED / "recompiled"), launches[1][launches[1].index("-cp") + 1])
        for command in launches:
            classpath = command[command.index("-cp") + 1]
            self.assertIn(str(CANDIDATE / "proof/lib"), classpath)
            self.assertNotIn(str(PREPARED / "baseline/lib"), classpath)
            self.assertEqual(command[-1], "reopen")
            self.assertNotEqual(Path(command[-2]), PREPARED / "baseline/stores/state.sqlite")
        self.assertNotEqual(launches[0][-2], launches[1][-2], "Each consumer requires a fresh copy of the baseline store")

    def test_semantic_oracle_refuses_a_valid_store_with_unexpected_continued_state(self):
        # This is deliberately not a hash rejection: real candidate writes leave a healthy v13 store.
        # The frozen probe must still refuse it where the literal v7 baseline is required.
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / "advanced.sqlite"
            shutil.copyfile(PREPARED / "baseline/stores/state.sqlite", database)
            first = run_probe(PREPARED / "baseline/classes", CANDIDATE / "proof/lib", database, "reopen")
            self.assertEqual(first["finalVersion"], 13)
            with self.assertRaisesRegex(ValueError, "AssertionError: Snapshot version"):
                run_probe(PREPARED / "baseline/classes", CANDIDATE / "proof/lib", database, "reopen")

    def test_actual_api_inventory_contains_supported_nested_values_and_controls(self):
        manifest = json.loads((CANDIDATE / "manifest.json").read_text(encoding="utf-8"))
        actual = api_inventory(CANDIDATE / "payload" / artifact_name(manifest["coordinates"]["version"]))
        classes = actual["classes"]
        for name in ["EmbeddedRuntime", "PublicationReceipt$Target", "ProgressReceipt", "FactRetirementReceipt$Control",
                     "EmbeddedOptions$Storage", "SubscriptionClosedException$Reason"]:
            self.assertIn("io.zooglass.embedded." + name, classes)
        signatures = "\n".join(classes["io.zooglass.embedded.EmbeddedRuntime"])
        for method in ["publish(java.lang.String)", "advanceProgress(java.lang.String)", "retireFacts(java.lang.String)"]:
            self.assertIn(method, signatures)
        frozen = json.loads((PREPARED / "baseline/api.json").read_text(encoding="utf-8"))
        compare_api(frozen, actual, baseline_sha256=self.pin,
                    candidate_version=manifest["coordinates"]["version"])

    def test_frozen_source_bytecode_store_fixtures_and_inventory_cannot_be_changed(self):
        for name in ["consumer/CompatibilityProbe.java", "classes/example/CompatibilityProbe.class",
                     "stores/state.sqlite", "creation.json", "api.json", "candidate.json"]:
            with self.subTest(name=name), tempfile.TemporaryDirectory() as directory:
                baseline = Path(shutil.copytree(PREPARED / "baseline", Path(directory) / "baseline"))
                path = baseline / name
                path.write_bytes(path.read_bytes() + b"changed")
                with self.assertRaises(ValueError):
                    verify_baseline(baseline, self.pin)
        for change in ["missing", "extra", "symlink"]:
            with self.subTest(change=change), tempfile.TemporaryDirectory() as directory:
                baseline = Path(shutil.copytree(PREPARED / "baseline", Path(directory) / "baseline"))
                if change == "missing":
                    (baseline / "stores/state.sqlite").unlink()
                elif change == "extra":
                    (baseline / "unexpected.txt").write_text("extra", encoding="utf-8")
                else:
                    (baseline / "linked-store").symlink_to(baseline / "stores/state.sqlite")
                with self.assertRaises(ValueError):
                    verify_baseline(baseline, self.pin)

    def test_resealing_a_changed_frozen_source_cannot_replace_the_independent_pin(self):
        with tempfile.TemporaryDirectory() as directory:
            baseline = Path(shutil.copytree(PREPARED / "baseline", Path(directory) / "baseline"))
            source = baseline / "consumer/CompatibilityProbe.java"
            source.write_bytes(source.read_bytes() + b"\n// changed fixture\n")
            path = baseline / "manifest.json"
            manifest = json.loads(path.read_text(encoding="utf-8"))
            manifest["files"]["consumer/CompatibilityProbe.java"] = digest(source)
            path.write_text(json.dumps(manifest), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "independently retained"):
                verify_baseline(baseline, self.pin)

    def test_invalid_or_wrong_baseline_pin_is_refused(self):
        for pin in [None, "", "not-a-digest", "0" * 64]:
            with self.subTest(pin=pin), self.assertRaises(ValueError):
                verify_baseline(PREPARED / "baseline", pin)

    def test_changed_recompiled_bytecode_or_candidate_api_requires_new_preparation(self):
        for name in ["recompiled/example/CompatibilityProbe.class", "candidate-api.json"]:
            with self.subTest(name=name), tempfile.TemporaryDirectory() as directory:
                prepared = Path(shutil.copytree(PREPARED, Path(directory) / "prepared"))
                path = prepared / name
                path.write_bytes(path.read_bytes() + b"changed")
                with self.assertRaises(ValueError):
                    verify_preparation(prepared, self.candidate_hash, self.pin, self.prepared_pin)
        with self.assertRaises(ValueError):
            verify_preparation(PREPARED, "0" * 64, self.pin, self.prepared_pin)
        with self.assertRaises(ValueError):
            verify_preparation(PREPARED, self.candidate_hash, "0" * 64, self.prepared_pin)

    def test_resealing_recompiled_class_and_manifest_cannot_replace_the_preparation_pin(self):
        with tempfile.TemporaryDirectory() as directory:
            prepared = Path(shutil.copytree(PREPARED, Path(directory) / "prepared"))
            consumer = prepared / "recompiled/example/CompatibilityProbe.class"
            consumer.write_bytes(consumer.read_bytes() + b"changed bytecode")
            path = prepared / "manifest.json"
            manifest = json.loads(path.read_text(encoding="utf-8"))
            manifest["files"]["recompiled/example/CompatibilityProbe.class"] = digest(consumer)
            path.write_text(json.dumps(manifest), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "independently retained"):
                verify_preparation(prepared, self.candidate_hash, self.pin, self.prepared_pin)

    def test_invalid_or_wrong_preparation_pin_is_refused(self):
        for pin in [None, "", "not-a-digest", "0" * 64]:
            with self.subTest(pin=pin), self.assertRaises(ValueError):
                verify_preparation(PREPARED, self.candidate_hash, self.pin, pin)


if __name__ == "__main__":
    unittest.main(verbosity=2)

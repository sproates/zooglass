#!/usr/bin/env python3
"""Independent checks of explicitly prepared unsigned release artifacts; never build or download."""
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET
from zipfile import BadZipFile, ZipFile

from coordinates import artifact_name, render_pom, validate_version
from release import compare_candidates, verify_candidate, write_archive


ROOT = Path(__file__).resolve().parent
REPOSITORY = ROOT.parents[1]
CANDIDATE = Path(os.environ.get("ZOOGLASS_RELEASE_CANDIDATE", ROOT / "target/release-candidate/first"))
PAYLOAD = CANDIDATE / "payload"
VERSION = os.environ.get("ZOOGLASS_RELEASE_VERSION", "0.1.0")
STEM = "zooglass-embedded-" + VERSION
NS = {"m": "http://maven.apache.org/POM/4.0.0"}


class ReleasePayloadTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not CANDIDATE.is_dir():
            raise RuntimeError("Missing release candidate; run explicit release preparation first")

    def test_pom_has_release_coordinates_and_public_project_metadata(self):
        root = ET.parse(PAYLOAD / (STEM + ".pom")).getroot()
        self.assertEqual(root.findtext("m:groupId", namespaces=NS), "io.zooglass")
        self.assertEqual(root.findtext("m:artifactId", namespaces=NS), "zooglass-embedded")
        self.assertEqual(root.findtext("m:version", namespaces=NS), VERSION)
        self.assertIsNone(root.find("m:parent", NS))
        for path in ["m:name", "m:description", "m:url", "m:licenses/m:license/m:name",
                     "m:licenses/m:license/m:url", "m:developers/m:developer/m:id",
                     "m:scm/m:connection", "m:scm/m:developerConnection", "m:scm/m:url"]:
            self.assertTrue(root.findtext(path, namespaces=NS), path)
        self.assertEqual(root.findtext("m:url", namespaces=NS).rstrip("/"), "https://zooglass.io")
        self.assertEqual(root.findtext("m:licenses/m:license/m:name", namespaces=NS), "MIT License")
        self.assertNotIn("No supported embedding API", root.findtext("m:description", namespaces=NS))
        self.assertEqual(len(root.findall("m:dependencies/m:dependency", NS)), 3)
        dependencies = {
            (node.findtext("m:groupId", namespaces=NS), node.findtext("m:artifactId", namespaces=NS)):
            (node.findtext("m:version", namespaces=NS), node.findtext("m:scope", default="compile", namespaces=NS))
            for node in root.findall("m:dependencies/m:dependency", NS)
        }
        self.assertEqual(dependencies, {
            ("tools.jackson.core", "jackson-databind"): ("3.1.7", "compile"),
            ("org.slf4j", "slf4j-api"): ("2.0.18", "compile"),
            ("org.xerial", "sqlite-jdbc"): ("3.54.1.0", "runtime"),
        })
        self.assertNotIn("${", (PAYLOAD / (STEM + ".pom")).read_text(encoding="utf-8"))

    def test_binary_and_source_archives_match_approved_production_families_exactly(self):
        families = {"io/zooglass/" + name.replace(".", "/")
                    for name in (ROOT / "classes.txt").read_text(encoding="utf-8").splitlines()}
        licence = (REPOSITORY / "LICENSE").read_bytes()
        with ZipFile(CANDIDATE / "inputs/runtime.jar") as runtime, \
                ZipFile(CANDIDATE / "inputs/service.jar") as service, \
                ZipFile(PAYLOAD / (STEM + ".jar")) as binary, \
                ZipFile(PAYLOAD / (STEM + "-sources.jar")) as sources:
            expected_classes = {name for name in runtime.namelist()
                                if name.endswith(".class") and name[:-6].split("$", 1)[0] in families}
            self.assertEqual(set(binary.namelist()), expected_classes | {"META-INF/LICENSE"})
            self.assertEqual(len(binary.namelist()), len(expected_classes) + 1)
            for name in expected_classes:
                self.assertEqual(binary.read(name), runtime.read(name), name)
                self.assertEqual(binary.read(name), service.read("BOOT-INF/classes/" + name), name)
            expected_sources = {name + ".java" for name in families} | {"io/zooglass/embedded/package-info.java"}
            self.assertEqual(set(sources.namelist()), expected_sources | {"META-INF/LICENSE"})
            self.assertEqual(len(sources.namelist()), len(expected_sources) + 1)
            for name in expected_sources:
                self.assertEqual(sources.read(name), (ROOT.parent / "src/main/java" / name).read_bytes(), name)
            self.assertEqual(binary.read("META-INF/LICENSE"), licence)
            self.assertEqual(sources.read("META-INF/LICENSE"), licence)

    def test_archive_entries_are_sorted_timestamped_and_do_not_leak_local_paths(self):
        for suffix in [".jar", "-sources.jar", "-javadoc.jar"]:
            with self.subTest(suffix=suffix), ZipFile(PAYLOAD / (STEM + suffix)) as archive:
                names = archive.namelist()
                self.assertEqual(names, sorted(names))
                self.assertEqual(len(names), len(set(names)))
                self.assertEqual(len({entry.date_time for entry in archive.infolist()}), 1)
                for entry in archive.infolist():
                    self.assertFalse(entry.filename.startswith("/"), entry.filename)
                    self.assertNotIn("..", Path(entry.filename).parts)
                    self.assertNotIn(str(REPOSITORY).encode(), archive.read(entry), entry.filename)
                    self.assertNotIn(b"/Users/", archive.read(entry), entry.filename)

    def test_javadoc_contains_supported_api_pages_and_no_test_or_service_api_pages(self):
        with ZipFile(PAYLOAD / (STEM + "-javadoc.jar")) as archive:
            names = set(archive.namelist())
            self.assertIn("index.html", names)
            for name in ["EmbeddedRuntime", "EmbeddedOptions", "EmbeddedSubscription",
                         "PublicationReceipt", "ProgressReceipt", "FactRetirementReceipt",
                         "RuntimeUnavailableException", "SubscriptionClosedException"]:
                path = "io/zooglass/embedded/" + name + ".html"
                self.assertIn(path, names)
                self.assertGreater(len(archive.read(path)), 1000)
            self.assertFalse(any(name.startswith("io/zooglass/runtime/") for name in names))
            self.assertFalse(any(name.endswith("Test.html") or "TimelineHost" in name for name in names))


class ReleaseCoordinatesTest(unittest.TestCase):
    def test_release_version_is_explicit_and_cannot_be_a_snapshot_or_path(self):
        for version in ["0.1.0", "0.2.7", "1.0.0"]:
            self.assertEqual(validate_version(version, release=True), version)
        for version in ["", "0.1.0-SNAPSHOT", "${revision}", "../0.1.0", "0.1.0/extra", "0.1", " 0.1.0", "0.1.0\n"]:
            with self.subTest(version=version), self.assertRaises(ValueError):
                validate_version(version, release=True)
        self.assertEqual(validate_version("0.1.0-SNAPSHOT"), "0.1.0-SNAPSHOT")

    def test_one_version_controls_all_artifact_names_and_pom_coordinate(self):
        self.assertEqual(artifact_name("0.2.7"), "zooglass-embedded-0.2.7.jar")
        self.assertEqual(artifact_name("0.2.7", "sources"), "zooglass-embedded-0.2.7-sources.jar")
        self.assertEqual(artifact_name("0.2.7", "javadoc"), "zooglass-embedded-0.2.7-javadoc.jar")
        pom = ET.fromstring(render_pom("0.2.7"))
        self.assertEqual(pom.findtext("m:version", namespaces=NS), "0.2.7")
        self.assertEqual(pom.findtext("m:groupId", namespaces=NS), "io.zooglass")
        self.assertEqual(pom.findtext("m:artifactId", namespaces=NS), "zooglass-embedded")

    def test_pom_rendering_rejects_changed_coordinates_and_unresolved_properties(self):
        original = (ROOT / "pom.xml").read_text(encoding="utf-8")
        for document in [original.replace("<groupId>io.zooglass</groupId>", "<groupId>example.invalid</groupId>"),
                         original.replace("<artifactId>zooglass-embedded</artifactId>", "<artifactId>different</artifactId>"),
                         original.replace("<version>3.1.7</version>", "<version>${jackson.version}</version>")]:
            with self.subTest(document=document), tempfile.TemporaryDirectory() as directory:
                (Path(directory) / "pom.xml").write_text(document, encoding="utf-8")
                with patch("coordinates.ROOT", Path(directory)), self.assertRaises(ValueError):
                    render_pom("0.1.0")

    def test_archive_bytes_are_independent_of_entry_order_and_destination(self):
        with tempfile.TemporaryDirectory() as directory:
            first, second = Path(directory) / "first.jar", Path(directory) / "second.jar"
            write_archive(first, {"z/value.txt": b"last", "a/value.txt": b"first"})
            write_archive(second, {"a/value.txt": b"first", "z/value.txt": b"last"})
            self.assertEqual(first.read_bytes(), second.read_bytes())
            with ZipFile(first) as archive:
                self.assertEqual(archive.namelist(), ["a/value.txt", "z/value.txt"])
                self.assertEqual(archive.read("z/value.txt"), b"last")
                self.assertEqual(archive.read("a/value.txt"), b"first")


class ReleaseVerificationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not CANDIDATE.is_dir():
            raise RuntimeError("Missing release candidate; run explicit release preparation first")

    def test_manifest_binds_exact_payload_inputs_and_dependency_bytes_without_running_tools(self):
        # Git may inspect provenance; verification must never compile or resolve dependencies.
        run = subprocess.run
        def read_only_git(command, *args, **kwargs):
            self.assertEqual(Path(command[0]).name, "git", command)
            return run(command, *args, **kwargs)
        with patch("subprocess.run", side_effect=read_only_git):
            verified = verify_candidate(CANDIDATE)
        manifest = json.loads((CANDIDATE / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(verified, manifest)
        self.assertEqual(manifest["coordinates"], {
            "groupId": "io.zooglass", "artifactId": "zooglass-embedded", "version": VERSION})
        expected_names = {STEM + suffix for suffix in [".jar", ".pom", "-sources.jar", "-javadoc.jar"]}
        self.assertEqual(set(manifest["payload"]), expected_names)
        self.assertEqual({path.name for path in PAYLOAD.iterdir()}, expected_names)
        for name, digest in manifest["payload"].items():
            self.assertEqual(digest, sha256((PAYLOAD / name).read_bytes()).hexdigest(), name)
        self.assertEqual(set(manifest["inputs"]), {"service.jar", "runtime.jar"})
        for name, digest in manifest["inputs"].items():
            self.assertEqual(digest, sha256((CANDIDATE / "inputs" / name).read_bytes()).hexdigest(), name)
        self.assertRegex(manifest["source"]["commit"], r"^[0-9a-f]{40}$")
        self.assertRegex(manifest["source"]["tree"], r"^[0-9a-f]{40}$")
        self.assertTrue(manifest["source"]["files"])
        for name, digest in manifest["source"]["files"].items():
            source = REPOSITORY / "LICENSE" if name == "META-INF/LICENSE" else ROOT.parent / "src/main/java" / name
            self.assertEqual(digest, sha256(source.read_bytes()).hexdigest(), name)
        with ZipFile(CANDIDATE / "inputs/service.jar") as service:
            self.assertEqual(set(manifest["dependencies"]), {
                "jackson-annotations-2.21.jar", "jackson-core-3.1.7.jar", "jackson-databind-3.1.7.jar",
                "slf4j-api-2.0.18.jar", "sqlite-jdbc-3.54.1.0.jar"})
            for name, digest in manifest["dependencies"].items():
                self.assertEqual(digest, sha256(service.read("BOOT-INF/lib/" + name)).hexdigest(), name)

    def test_changed_missing_extra_and_malformed_payloads_are_rejected(self):
        for mutation in ["changed", "missing", "extra", "malformed", "duplicate-entry"]:
            with self.subTest(mutation=mutation), tempfile.TemporaryDirectory() as directory:
                candidate = self.copy_candidate(directory)
                jar = candidate / "payload" / (STEM + "-sources.jar")
                if mutation == "changed":
                    jar.write_bytes(jar.read_bytes() + b"changed")
                elif mutation == "missing":
                    jar.unlink()
                elif mutation == "extra":
                    (candidate / "payload" / "unexpected.jar").write_bytes(b"extra")
                elif mutation == "malformed":
                    jar.write_bytes(b"not a ZIP archive")
                    self.rehash(candidate, jar)
                else:
                    with ZipFile(jar) as original:
                        name = original.namelist()[0]
                        data = original.read(name)
                    with self.assertWarns(UserWarning), ZipFile(jar, "a") as modified:
                        modified.writestr(name, data)
                    self.rehash(candidate, jar)
                with self.assertRaises((ValueError, OSError, BadZipFile)):
                    verify_candidate(candidate)

    def test_sources_cannot_be_added_removed_or_changed_even_with_recomputed_hashes(self):
        for mutation in ["extra", "missing", "changed"]:
            with self.subTest(mutation=mutation), tempfile.TemporaryDirectory() as directory:
                candidate = self.copy_candidate(directory)
                jar = candidate / "payload" / (STEM + "-sources.jar")
                with ZipFile(jar) as archive:
                    entries = {name: archive.read(name) for name in archive.namelist()}
                name = "io/zooglass/embedded/EmbeddedRuntime.java"
                if mutation == "extra":
                    entries["io/zooglass/runtime/TimelineHost.java"] = b"test hook"
                elif mutation == "missing":
                    del entries[name]
                else:
                    entries[name] += b"\n// unrelated edit\n"
                write_archive(jar, entries)
                self.rehash(candidate, jar)
                with self.assertRaises(ValueError):
                    verify_candidate(candidate)

    def test_binary_cannot_diverge_from_production_even_with_recomputed_hash(self):
        with tempfile.TemporaryDirectory() as directory:
            candidate = self.copy_candidate(directory)
            jar = candidate / "payload" / (STEM + ".jar")
            with ZipFile(jar) as archive:
                entries = {name: archive.read(name) for name in archive.namelist()}
            entries["io/zooglass/embedded/EmbeddedRuntime.class"] += b"changed"
            write_archive(jar, entries)
            self.rehash(candidate, jar)
            with self.assertRaises(ValueError):
                verify_candidate(candidate)

    def test_rehashed_pom_cannot_change_the_resolved_version_or_project_metadata(self):
        for mutation in ["version", "metadata"]:
            with self.subTest(mutation=mutation), tempfile.TemporaryDirectory() as directory:
                candidate = self.copy_candidate(directory)
                pom = candidate / "payload" / (STEM + ".pom")
                tree = ET.fromstring(pom.read_bytes())
                node = tree.find("m:version" if mutation == "version" else "m:description", NS)
                node.text = "0.2.7" if mutation == "version" else "unrelated artifact"
                pom.write_bytes(ET.tostring(tree, encoding="utf-8", xml_declaration=True))
                self.rehash(candidate, pom)
                with self.assertRaises(ValueError):
                    verify_candidate(candidate)

    def test_rehashed_javadoc_cannot_claim_a_different_setup_version(self):
        from release_javadoc import PACKAGE_PAGE
        for old_version in ["0.0.1", "1.2.3"]:
            with self.subTest(old_version=old_version), tempfile.TemporaryDirectory() as directory:
                candidate = self.copy_candidate(directory)
                jar = candidate / "payload" / (STEM + "-javadoc.jar")
                with ZipFile(jar) as archive:
                    entries = {name: archive.read(name) for name in archive.namelist()}
                original = entries[PACKAGE_PAGE]
                entries[PACKAGE_PAGE] = original.replace(
                    ('id="release-version">' + VERSION + '</span>').encode(),
                    ('id="release-version">' + old_version + '</span>').encode())
                self.assertNotEqual(entries[PACKAGE_PAGE], original)
                write_archive(jar, entries)
                self.rehash(candidate, jar)
                with self.assertRaisesRegex(ValueError, "Javadoc setup version"):
                    verify_candidate(candidate)

    def test_wrong_coordinates_stale_source_or_input_identity_are_rejected(self):
        for mutation in ["snapshot", "coordinate", "source", "input"]:
            with self.subTest(mutation=mutation), tempfile.TemporaryDirectory() as directory:
                candidate = self.copy_candidate(directory)
                path = candidate / "manifest.json"
                manifest = json.loads(path.read_text(encoding="utf-8"))
                if mutation == "snapshot":
                    manifest["coordinates"]["version"] = "0.1.0-SNAPSHOT"
                elif mutation == "coordinate":
                    manifest["coordinates"]["groupId"] = "example.invalid"
                elif mutation == "source":
                    name = next(iter(manifest["source"]["files"]))
                    manifest["source"]["files"][name] = "0" * 64
                else:
                    (candidate / "inputs/runtime.jar").write_bytes(b"stale runtime")
                path.write_text(json.dumps(manifest), encoding="utf-8")
                with self.assertRaises((ValueError, OSError, BadZipFile)):
                    verify_candidate(candidate)

    def test_comparison_refuses_a_different_unsigned_payload(self):
        with tempfile.TemporaryDirectory() as directory:
            candidate = self.copy_candidate(directory)
            compare_candidates(CANDIDATE, candidate)
            jar = candidate / "payload" / (STEM + "-javadoc.jar")
            with ZipFile(jar) as archive:
                entries = {name: archive.read(name) for name in archive.namelist()}
            entries["index.html"] += b"\n<!-- different unsigned payload -->\n"
            write_archive(jar, entries)
            self.rehash(candidate, jar)
            with self.assertRaises(ValueError):
                compare_candidates(CANDIDATE, candidate)

    @staticmethod
    def copy_candidate(directory):
        return Path(shutil.copytree(CANDIDATE, Path(directory) / "candidate"))

    @staticmethod
    def rehash(candidate, payload):
        path = candidate / "manifest.json"
        manifest = json.loads(path.read_text(encoding="utf-8"))
        manifest["payload"][payload.name] = sha256(payload.read_bytes()).hexdigest()
        path.write_text(json.dumps(manifest), encoding="utf-8")


if __name__ == "__main__":
    unittest.main(verbosity=2)

#!/usr/bin/env python3
"""Verify prepared artifacts only. No Maven invocation, compilation or download."""
import os
import argparse
from coordinates import artifact_name, prepared_version, render_pom
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from artifact import (REGISTRATION_EXAMPLE, REGISTRATION_MAIN, ARTIFACT, EXAMPLE, EXAMPLE_MAIN, PROGRESS_EXAMPLE, PROGRESS_MAIN, FACT_EXAMPLE, FACT_MAIN, EXTERNAL, OUTPUT, PROBE, PROBE_CLASS, ROOT, approved_entries,
                      check_archive, check_consumer, check_preparation)


LIBRARIES = OUTPUT / "lib"
JAR = OUTPUT / artifact_name(prepared_version(OUTPUT)) if (OUTPUT / "coordinates.json").exists() else OUTPUT / ARTIFACT


def check_references(archive):
    # Never include another copy of the embedded JAR when checking for missing types.
    dependencies = os.pathsep.join(str(LIBRARIES / name) for name in sorted(EXTERNAL))
    result = subprocess.run(
        ["jdeps", "--multi-release", "25", "--missing-deps", "--class-path", dependencies, archive],
        capture_output=True, text=True, timeout=60, check=True)
    if result.stdout.strip():
        raise ValueError("Missing embedded dependencies: " + result.stdout)


class PackagingTest(unittest.TestCase):
    def test_registration_application(self):
        check_preparation(OUTPUT)
        check_archive(JAR, approved_entries())
        classpath = os.pathsep.join([str(OUTPUT / "registration-classes"), str(LIBRARIES / "*")])
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary) / "registration"
            command = ["java", "--enable-native-access=ALL-UNNAMED", "-cp", classpath,
                       REGISTRATION_MAIN, str(directory)]
            missing = subprocess.run([*command, "reopen"], capture_output=True, text=True, timeout=60)
            self.assertNotEqual(missing.returncode, 0)
            self.assertFalse(directory.exists())
            for mode in ["create", "reopen"]:
                result = subprocess.run([*command, mode], capture_output=True, text=True, timeout=60)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertIn("Registration consumer " + mode + ": passed", result.stdout)
            before = {p.name: p.read_bytes() for p in directory.iterdir() if p.is_file()}
            repeated = subprocess.run([*command, "create"], capture_output=True, text=True, timeout=60)
            self.assertNotEqual(repeated.returncode, 0)
            self.assertEqual(before, {p.name: p.read_bytes() for p in directory.iterdir() if p.is_file()})

    def test_order_application(self):
        check_preparation(OUTPUT)
        check_archive(JAR, approved_entries())
        check_consumer(LIBRARIES, JAR)
        classpath = os.pathsep.join([str(OUTPUT / "example-classes"), str(LIBRARIES / "*")])
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / "orders.sqlite"
            command = ["java", "--enable-native-access=ALL-UNNAMED", "-cp", classpath,
                       EXAMPLE_MAIN, EXAMPLE / "configuration.json", EXAMPLE / "publications.json", database]
            result = subprocess.run(command, capture_output=True, text=True, timeout=60)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("Embedded orders passed", result.stdout)
            self.assertTrue(database.is_file())
            # A rerun must not silently adopt a previous walkthrough's state.
            original = database.read_bytes()
            repeated = subprocess.run(command, capture_output=True, text=True, timeout=60)
            self.assertNotEqual(repeated.returncode, 0)
            self.assertIn("FileAlreadyExistsException", repeated.stderr)
            self.assertEqual(database.read_bytes(), original)

    def test_progress_application_across_processes(self):
        check_preparation(OUTPUT)
        check_archive(JAR, approved_entries())
        check_consumer(LIBRARIES, JAR)
        classpath = os.pathsep.join([str(OUTPUT / "progress-classes"), str(LIBRARIES / "*")])
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / "progress.sqlite"
            command = ["java", "--enable-native-access=ALL-UNNAMED", "-cp", classpath,
                       PROGRESS_MAIN, PROGRESS_EXAMPLE / "configuration.json",
                       PROGRESS_EXAMPLE / "publications.json", PROGRESS_EXAMPLE / "controls.json", database]
            missing = subprocess.run([*command, "reopen"], capture_output=True, text=True, timeout=60)
            self.assertNotEqual(missing.returncode, 0)
            self.assertFalse(database.exists(), "Reopen must not initialise missing state")
            for mode in ["create", "reopen"]:
                result = subprocess.run([*command, mode], capture_output=True, text=True, timeout=60)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertIn("Embedded progress " + mode + " passed", result.stdout)
            original = database.read_bytes()
            repeated = subprocess.run([*command, "create"], capture_output=True, text=True, timeout=60)
            self.assertNotEqual(repeated.returncode, 0)
            self.assertIn("FileAlreadyExistsException", repeated.stderr)
            self.assertEqual(database.read_bytes(), original)

    def test_fact_application_across_processes(self):
        check_preparation(OUTPUT)
        check_archive(JAR, approved_entries())
        check_consumer(LIBRARIES, JAR)
        classpath = os.pathsep.join([str(OUTPUT / "facts-classes"), str(LIBRARIES / "*")])
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / "facts.sqlite"
            capacity = Path(str(database) + ".capacity")
            command = ["java", "--enable-native-access=ALL-UNNAMED", "-cp", classpath,
                       FACT_MAIN, FACT_EXAMPLE / "configuration.json",
                       FACT_EXAMPLE / "publications.json", FACT_EXAMPLE / "controls.json", database]
            missing = subprocess.run([*command, "reopen"], capture_output=True, text=True, timeout=60)
            self.assertNotEqual(missing.returncode, 0)
            self.assertFalse(database.exists(), "Reopen must not initialise missing state")
            self.assertFalse(capacity.exists())
            # Reserving the second file must preserve it and release only the new first file.
            capacity.write_bytes(b"existing capacity store")
            conflict = subprocess.run([*command, "create"], capture_output=True, text=True, timeout=60)
            self.assertNotEqual(conflict.returncode, 0)
            self.assertIn("FileAlreadyExistsException", conflict.stderr)
            self.assertFalse(database.exists())
            self.assertEqual(capacity.read_bytes(), b"existing capacity store")
            capacity.unlink()
            for mode in ["memory", "create", "reopen"]:
                result = subprocess.run([*command, mode], capture_output=True, text=True, timeout=60)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertIn("Embedded facts " + mode + " passed", result.stdout)
                if mode == "memory":
                    self.assertFalse(database.exists())
                    self.assertFalse(capacity.exists())
            original = {path: path.read_bytes() for path in [database, capacity]}
            repeated = subprocess.run([*command, "create"], capture_output=True, text=True, timeout=60)
            self.assertNotEqual(repeated.returncode, 0)
            self.assertIn("FileAlreadyExistsException", repeated.stderr)
            for path, data in original.items():
                self.assertEqual(path.read_bytes(), data)

    def test_prepared_consumer(self):
        check_archive(JAR, approved_entries())
        check_consumer(LIBRARIES, JAR)
        self.assertEqual((OUTPUT / "pom.xml").read_bytes(), render_pom(prepared_version(OUTPUT)))
        check_preparation(OUTPUT)
        self.assertEqual([path for path in (OUTPUT / "classes").rglob("*") if path.is_file()],
                         [OUTPUT / PROBE_CLASS], "Unexpected classes on the consumer classpath")
        check_references(JAR)
        classpath = os.pathsep.join([str(OUTPUT / "classes"), str(LIBRARIES / "*")])
        with tempfile.TemporaryDirectory() as directory:
            command = ["java", "--enable-native-access=ALL-UNNAMED", "-cp", classpath, PROBE]
            subprocess.run(command, check=True, timeout=60)
            database = Path(directory) / "probe.sqlite"
            # Separate JVMs prove ownership release and durable identity recovery.
            subprocess.run([*command, database, "committed"], check=True, timeout=60)
            subprocess.run([*command, database, "duplicate"], check=True, timeout=60)

    def test_rejects_stale_example_classes_and_inputs(self):
        with tempfile.TemporaryDirectory() as directory:
            prepared = Path(directory) / "prepared"
            prepared.mkdir()
            shutil.copyfile(OUTPUT / "probe.json", prepared / "probe.json")
            shutil.copyfile(OUTPUT / "coordinates.json", prepared / "coordinates.json")
            for name in ["classes", "example-classes", "progress-classes", "facts-classes", "registration-classes"]:
                shutil.copytree(OUTPUT / name, prepared / name)
            main = prepared / "example-classes" / (EXAMPLE_MAIN.replace(".", "/") + ".class")
            original = main.read_bytes()
            main.write_bytes(original + b"changed")
            with self.assertRaisesRegex(ValueError, "rerun explicit preparation"):
                check_preparation(prepared)
            main.write_bytes(original)
            check_preparation(prepared)

            registration = prepared / "registration-classes" / (REGISTRATION_MAIN.replace(".", "/") + ".class")
            original = registration.read_bytes()
            registration.write_bytes(original + b"changed")
            with self.assertRaisesRegex(ValueError, "rerun explicit preparation"):
                check_preparation(prepared)
            registration.write_bytes(original)
            check_preparation(prepared)

            source = Path(directory) / "registration"
            shutil.copytree(REGISTRATION_EXAMPLE, source)
            (source / "src/main/java/example/EmbeddedRegistration.java").write_text("changed", encoding="utf-8")
            with patch("artifact.REGISTRATION_EXAMPLE", source):
                with self.assertRaisesRegex(ValueError, "rerun explicit preparation"):
                    check_preparation(prepared)

            example = Path(directory) / "example"
            shutil.copytree(EXAMPLE, example)
            (example / "publications.json").write_text("[]", encoding="utf-8")
            with patch("artifact.EXAMPLE", example):
                with self.assertRaisesRegex(ValueError, "rerun explicit preparation"):
                    check_preparation(prepared)

    def test_rejects_stale_progress_classes_and_controls(self):
        with tempfile.TemporaryDirectory() as directory:
            prepared = Path(directory) / "prepared"
            prepared.mkdir()
            shutil.copyfile(OUTPUT / "probe.json", prepared / "probe.json")
            shutil.copyfile(OUTPUT / "coordinates.json", prepared / "coordinates.json")
            for name in ["classes", "example-classes", "progress-classes", "facts-classes", "registration-classes"]:
                shutil.copytree(OUTPUT / name, prepared / name)
            main = prepared / "progress-classes" / (PROGRESS_MAIN.replace(".", "/") + ".class")
            original = main.read_bytes()
            main.write_bytes(original + b"changed")
            with self.assertRaisesRegex(ValueError, "rerun explicit preparation"):
                check_preparation(prepared)
            main.write_bytes(original)
            check_preparation(prepared)
            example = Path(directory) / "progress"
            shutil.copytree(PROGRESS_EXAMPLE, example)
            (example / "controls.json").write_text("[]", encoding="utf-8")
            with patch("artifact.PROGRESS_EXAMPLE", example):
                with self.assertRaisesRegex(ValueError, "rerun explicit preparation"):
                    check_preparation(prepared)

    def test_rejects_stale_fact_classes_and_fixtures(self):
        with tempfile.TemporaryDirectory() as directory:
            prepared = Path(directory) / "prepared"
            prepared.mkdir()
            shutil.copyfile(OUTPUT / "probe.json", prepared / "probe.json")
            shutil.copyfile(OUTPUT / "coordinates.json", prepared / "coordinates.json")
            for name in ["classes", "example-classes", "progress-classes", "facts-classes", "registration-classes"]:
                shutil.copytree(OUTPUT / name, prepared / name)
            main = prepared / "facts-classes" / (FACT_MAIN.replace(".", "/") + ".class")
            original = main.read_bytes()
            main.write_bytes(original + b"changed")
            with self.assertRaisesRegex(ValueError, "rerun explicit preparation"):
                check_preparation(prepared)
            main.write_bytes(original)
            check_preparation(prepared)
            example = Path(directory) / "facts"
            shutil.copytree(FACT_EXAMPLE, example)
            for fixture in ["configuration.json", "publications.json", "controls.json",
                            "capacity-configuration.json", "capacity-publications.json", "capacity-controls.json"]:
                path = example / fixture
                original = path.read_bytes()
                path.write_text("[]", encoding="utf-8")
                with patch("artifact.FACT_EXAMPLE", example):
                    with self.assertRaisesRegex(ValueError, "rerun explicit preparation"):
                        check_preparation(prepared)
                path.write_bytes(original)

    def test_rejects_missing_projection_dependency(self):
        with tempfile.TemporaryDirectory() as directory:
            incomplete = Path(directory) / "incomplete.jar"
            with ZipFile(JAR) as source, ZipFile(incomplete, "w") as modified:
                for entry in source.infolist():
                    if entry.filename != "io/zooglass/api/ViewSnapshot.class":
                        modified.writestr(entry.filename, source.read(entry))
            with self.assertRaisesRegex(ValueError, "io.zooglass.api.ViewSnapshot"):
                check_references(incomplete)

    def test_rejects_unapproved_entries_and_changed_classes(self):
        expected = approved_entries()
        with tempfile.TemporaryDirectory() as directory:
            changed = Path(directory) / "changed.jar"
            with ZipFile(JAR) as source, ZipFile(changed, "w") as modified:
                for entry in source.infolist():
                    data = source.read(entry)
                    if entry.filename == "io/zooglass/runtime/ViewCoordinator.class":
                        data += b"changed"
                    modified.writestr(entry.filename, data)
            with self.assertRaisesRegex(ValueError, "class differs from production"):
                check_archive(changed, expected)
            with ZipFile(changed, "a") as modified:
                modified.writestr("META-INF/spring/org.springframework.boot.autoconfigure.AutoConfiguration.imports", b"")
            with self.assertRaisesRegex(ValueError, "approved class inventory"):
                check_archive(changed, expected)

    def test_rejects_extra_consumer_dependency(self):
        with tempfile.TemporaryDirectory() as directory:
            libraries = Path(directory) / "lib"
            shutil.copytree(LIBRARIES, libraries)
            (libraries / "spring-core.jar").touch()
            with self.assertRaisesRegex(ValueError, "Unexpected consumer dependency inventory"):
                check_consumer(libraries, JAR)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--prepared", type=Path, default=OUTPUT)
    parser.add_argument("--inputs", type=Path, help="Candidate input service/runtime JAR directory")
    options, remaining = parser.parse_known_args()
    if options.inputs:
        import artifact
        artifact.SERVICE = options.inputs.resolve() / "service.jar"
        artifact.RUNTIME = options.inputs.resolve() / "runtime.jar"
    OUTPUT = options.prepared.resolve()
    LIBRARIES = OUTPUT / "lib"
    JAR = OUTPUT / artifact_name(prepared_version(OUTPUT)) if (OUTPUT / "coordinates.json").exists() else OUTPUT / ARTIFACT
    if not JAR.is_file():
        raise SystemExit("Missing embedded proof. Run embedded/prepare.py explicitly first.")
    unittest.main(argv=[__file__, *remaining], verbosity=2)

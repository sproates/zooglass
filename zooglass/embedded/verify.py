#!/usr/bin/env python3
"""Verify prepared artifacts only. No Maven invocation, compilation or download."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from zipfile import ZipFile

from artifact import (ARTIFACT, EXTERNAL, OUTPUT, PROBE, PROBE_CLASS, ROOT, approved_entries,
                      check_archive, check_consumer, probe_identity)


LIBRARIES = OUTPUT / "lib"
JAR = OUTPUT / ARTIFACT


def check_references(archive):
    # Never include another copy of the embedded JAR when checking for missing types.
    dependencies = os.pathsep.join(str(LIBRARIES / name) for name in sorted(EXTERNAL))
    result = subprocess.run(
        ["jdeps", "--multi-release", "25", "--missing-deps", "--class-path", dependencies, archive],
        capture_output=True, text=True, timeout=60, check=True)
    if result.stdout.strip():
        raise ValueError("Missing embedded dependencies: " + result.stdout)


class PackagingTest(unittest.TestCase):
    def test_prepared_consumer(self):
        check_archive(JAR, approved_entries())
        check_consumer(LIBRARIES, JAR)
        self.assertEqual((OUTPUT / "pom.xml").read_bytes(), (ROOT / "pom.xml").read_bytes())
        self.assertEqual(json.loads((OUTPUT / "probe.json").read_text(encoding="utf-8")),
                         probe_identity(OUTPUT), "Probe changed; rerun explicit preparation")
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
    if not JAR.is_file():
        raise SystemExit("Missing embedded proof. Run embedded/prepare.py explicitly first.")
    unittest.main(verbosity=2)

"""Host Java selection must match the prepared service launchers; no JVM is started."""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import operational_inputs


class JavaIdentityTests(unittest.TestCase):
    def test_java_home_takes_precedence_over_a_different_path_java(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            home = root / 'selected-jdk'
            fallback = root / 'path-jdk'
            for directory, version in [(home / 'bin', 'selected Java'), (fallback, 'PATH Java')]:
                directory.mkdir(parents=True)
                executable = directory / 'java'
                executable.write_text('#!/bin/sh\nprintf "' + version + '\\n"\n')
                executable.chmod(0o755)
            with patch.dict(os.environ, {'JAVA_HOME': str(home), 'PATH': str(fallback)}):
                identity = operational_inputs.selected_java_identity()
            self.assertEqual(identity, {'executable': str((home / 'bin/java').resolve()),
                                        'version': 'selected Java'})

    def test_without_java_home_records_the_resolved_path_executable(self):
        with tempfile.TemporaryDirectory() as temporary:
            executable = Path(temporary) / 'java'
            executable.write_text('#!/bin/sh\nprintf "PATH Java\\n"\n')
            executable.chmod(0o755)
            with patch.dict(os.environ, {'JAVA_HOME': '', 'PATH': temporary}):
                self.assertEqual(operational_inputs.selected_java_identity(),
                                 {'executable': str(executable.resolve()), 'version': 'PATH Java'})

    def test_missing_selected_java_never_falls_back(self):
        with patch.dict(os.environ, {'JAVA_HOME': '/nonexistent/selected-jdk'}):
            with self.assertRaises((FileNotFoundError, ValueError)):
                operational_inputs.selected_java_identity()


if __name__ == '__main__':
    unittest.main(verbosity=2)

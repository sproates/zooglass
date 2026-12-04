"""Regression for stale sibling-client source or classes; never prepares artifacts."""
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest


class PreparationContract(unittest.TestCase):
    def test_changed_client_source_and_classes_are_refused(self):
        adapter = pathlib.Path(__file__).resolve().parents[1]
        client = adapter.parents[1] / 'clients/java'
        with tempfile.TemporaryDirectory(prefix='kafka-preparation-') as temporary:
            root = pathlib.Path(temporary)
            copied_adapter = root / 'adapters/kafka'
            copied_client = root / 'clients/java'
            copied_storage = root / 'adapters/storage'
            shutil.copytree(adapter, copied_adapter, ignore=shutil.ignore_patterns('__pycache__', 'qualification'))
            shutil.copytree(client, copied_client, ignore=shutil.ignore_patterns('__pycache__'))
            shutil.copytree(adapter.parent / 'storage', copied_storage, ignore=shutil.ignore_patterns('__pycache__', 'dependency'))
            def check():
                return subprocess.run([sys.executable, str(copied_adapter / 'artifacts.py'), '--check'], capture_output=True, text=True)
            self.assertEqual(check().returncode, 0)
            storage_source = copied_storage / 'src/main/java/io/zooglass/adapter/storage/JournalDatabase.java'
            original_storage = storage_source.read_bytes()
            storage_source.write_bytes(original_storage + b'\n// changed storage\n')
            self.assertNotEqual(check().returncode, 0, 'Adapter accepted stale storage source')
            storage_source.write_bytes(original_storage)
            source = copied_client / 'src/main/java/io/zooglass/client/Producer.java'
            original = source.read_bytes()
            source.write_bytes(original + b'\n// changed source\n')
            self.assertNotEqual(check().returncode, 0, 'Adapter accepted stale publication-client source')
            source.write_bytes(original)
            compiled = copied_client / 'target/classes/io/zooglass/client/Producer.class'
            compiled.write_bytes(compiled.read_bytes() + b'changed-preparation')
            subprocess.run([sys.executable, str(copied_client / 'artifacts.py'), '--record'], check=True)
            self.assertNotEqual(check().returncode, 0, 'Adapter accepted a different client preparation')


if __name__ == '__main__':
    unittest.main()

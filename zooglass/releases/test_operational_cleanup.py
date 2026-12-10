"""Owned PostgreSQL bind-data cleanup controls; no Docker or Java needed."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import operational_cleanup as cleanup

IMAGE = 'postgres:18.7-bookworm@sha256:' + 'a' * 64


class CleanupTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.parent = Path(self.temp.name).resolve()
        self.private = self.parent / 'zg-release-ha-owned'; self.private.mkdir()
        self.fixture = self.private / 'handover/case-02-orderly-handover/fixture'
        self.data = self.fixture / 'database-data'; self.data.mkdir(parents=True)
        (self.fixture / 'ownership.json').write_text(json.dumps({'runId': 'abcdef012345'}))
        self.calls = []
        self.fail_run = False
        self.remain = False

    def docker(self, args, **options):
        self.calls.append((args, options))
        if args[0] == 'run' and self.fail_run:
            raise RuntimeError('fixture helper failed')
        stdout = 'remaining' if self.remain and args[0] == 'ps' else ''
        return subprocess.CompletedProcess(['docker', *args], 0, stdout, '')

    def test_owned_data_permissions_are_repaired_before_host_removal(self):
        original = cleanup.shutil.rmtree
        def remove(path):
            # Regression oracle: Linux owner-only PG directories cannot be removed
            # by the host user until the bounded helper has returned ownership.
            if not any(args[0] == 'run' for args, _ in self.calls):
                raise PermissionError('PostgreSQL-owned directory')
            self.assertEqual(path, self.private)
            return original(path)
        with patch.object(cleanup, 'docker', side_effect=self.docker), patch.object(cleanup.shutil, 'rmtree', side_effect=remove):
            cleanup.cleanup(self.private, self.parent, IMAGE)
        self.assertFalse(self.private.exists())
        run = next(args for args, _ in self.calls if args[0] == 'run')
        self.assertIn('--pull=never', run)
        self.assertIn('--network=none', run)
        self.assertIn('--read-only', run)
        self.assertEqual(f'type=bind,source={self.data},target=/owned', run[run.index('--mount') + 1])
        self.assertEqual(IMAGE, run[run.index('/bin/sh') + 1])
        self.assertEqual([str(os.getuid()), str(os.getgid())], run[-2:])
        script = run[run.index('-c') + 1]
        self.assertIn('find /owned -xdev -type d', script)
        self.assertNotIn('-L', script)
        self.assertNotIn('rm ', script)
        self.assertEqual(['ps', 'network', 'run', 'rm', 'ps'], [args[0] for args, _ in self.calls])

    def test_live_fixture_blocks_permission_changes_and_deletion(self):
        self.remain = True
        with patch.object(cleanup, 'docker', side_effect=self.docker), self.assertRaisesRegex(RuntimeError, 'resources remain'):
            cleanup.cleanup(self.private, self.parent, IMAGE)
        self.assertTrue(self.private.exists())
        self.assertFalse(any(args[0] == 'run' for args, _ in self.calls))

    def test_ambiguous_helper_is_removed_and_failure_preserves_private_files(self):
        self.fail_run = True
        with patch.object(cleanup, 'docker', side_effect=self.docker), self.assertRaisesRegex(RuntimeError, 'helper failed'):
            cleanup.cleanup(self.private, self.parent, IMAGE)
        self.assertEqual(['run', 'rm', 'ps'], [args[0] for args, _ in self.calls][-3:])
        self.assertTrue(self.private.exists())

    def test_uncertain_helper_cleanup_prevents_host_deletion(self):
        def execute(args, **options):
            result = self.docker(args, **options)
            if args[0] == 'ps' and any('name=' in part for part in args): result.stdout = 'helper-remains'
            return result
        with patch.object(cleanup, 'docker', side_effect=execute), self.assertRaisesRegex(RuntimeError, 'helper remains'):
            cleanup.cleanup(self.private, self.parent, IMAGE)
        self.assertTrue(self.private.exists())

    def test_unknown_path_symlink_or_ownership_never_starts_helper(self):
        with patch.object(cleanup, 'docker') as docker:
            with self.assertRaises(ValueError): cleanup.cleanup(self.parent, self.parent, IMAGE)
            target = self.parent / 'unrelated'; target.mkdir()
            self.data.rmdir(); self.data.symlink_to(target, target_is_directory=True)
            with self.assertRaisesRegex(ValueError, 'symlink'): cleanup.cleanup(self.private, self.parent, IMAGE)
            self.data.unlink(); self.data.mkdir()
            (self.fixture / 'ownership.json').write_text('{"runId":"wrong"}')
            with self.assertRaisesRegex(ValueError, 'ownership'): cleanup.cleanup(self.private, self.parent, IMAGE)
            docker.assert_not_called()
            self.assertTrue(target.exists())

    def test_network_created_before_data_directory_still_blocks_cleanup(self):
        self.data.rmdir()
        def inspect(args, **options):
            result = self.docker(args, **options)
            if args[0] == 'network': result.stdout = 'owned-network'
            return result
        with patch.object(cleanup, 'docker', side_effect=inspect), self.assertRaisesRegex(RuntimeError, 'resources remain'):
            cleanup.cleanup(self.private, self.parent, IMAGE)
        self.assertTrue((self.fixture / 'ownership.json').exists())
        self.assertEqual(['ps', 'network'], [args[0] for args, _ in self.calls])

    def test_early_failure_without_database_data_needs_no_helper(self):
        self.data.rmdir()
        (self.fixture / 'ownership.json').unlink()
        with patch.object(cleanup, 'docker') as docker:
            cleanup.cleanup(self.private, self.parent, IMAGE)
            docker.assert_not_called()
        self.assertFalse(self.private.exists())

    def two_fixtures(self):
        other = self.private / 'cases/case-03-termination-before-commit/fixture'
        (other / 'database-data').mkdir(parents=True)
        (other / 'ownership.json').write_text(json.dumps({'runId': '123456abcdef'}))
        return [str(self.fixture.relative_to(self.private)), str(other.relative_to(self.private))]

    def test_multiple_fixtures_are_all_checked_before_any_permission_repair(self):
        paths = self.two_fixtures()
        with patch.object(cleanup, 'docker', side_effect=self.docker):
            cleanup.cleanup(self.private, self.parent, IMAGE, fixture_paths=paths)
        self.assertEqual(['ps', 'network', 'ps', 'network'], [args[0] for args, _ in self.calls[:4]])
        self.assertEqual(2, sum(args[0] == 'run' for args, _ in self.calls))
        self.assertFalse(self.private.exists())

    def test_later_live_fixture_blocks_all_permission_repairs(self):
        paths = self.two_fixtures()
        def inspect(args, **options):
            result = self.docker(args, **options)
            if args[0] == 'network' and 'label=zooglass.ha-fixture=123456abcdef' in args:
                result.stdout = 'still-running'
            return result
        with patch.object(cleanup, 'docker', side_effect=inspect), self.assertRaisesRegex(RuntimeError, 'resources remain'):
            cleanup.cleanup(self.private, self.parent, IMAGE, fixture_paths=paths)
        self.assertFalse(any(args[0] == 'run' for args, _ in self.calls))
        self.assertTrue(self.private.exists())

    def test_explicit_fixture_inventory_rejects_traversal_duplicates_and_excess(self):
        for paths in (['../unrelated/fixture'], ['/absolute/fixture'],
                      ['cases/case-15-invented/fixture'], [],
                      ['cases/case-01-a/fixture'] * 2):
            with self.subTest(paths=paths), patch.object(cleanup, 'docker') as docker:
                with self.assertRaisesRegex(ValueError, 'inventory'):
                    cleanup.cleanup(self.private, self.parent, IMAGE, fixture_paths=paths)
                docker.assert_not_called()
        self.assertTrue(self.private.exists())


if __name__ == '__main__': unittest.main()

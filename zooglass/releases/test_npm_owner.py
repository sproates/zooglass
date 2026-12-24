"""The npm owner check never contacts a registry during CI."""
import subprocess
import unittest
from unittest.mock import patch

import npm_owner


class OwnerTests(unittest.TestCase):
    def test_exact_owner_with_read_only_commands(self):
        with patch.object(subprocess, 'run', side_effect=[
                subprocess.CompletedProcess([], 0, 'alice\n'),
                subprocess.CompletedProcess([], 0, '{"alice":"owner"}')]) as run:
            npm_owner.check_owner('alice')
        profile, org = run.call_args_list
        self.assertEqual(profile.args[0][:5], ['npm', 'profile', 'get', 'name', '--json=false'])
        self.assertEqual(org.args[0][:6], ['npm', 'org', 'ls', 'zooglass', 'alice', '--json'])
        for call in (profile, org):
            self.assertIn('--registry=https://registry.npmjs.org/', call.args[0])
            self.assertEqual(call.kwargs['stdin'], subprocess.DEVNULL)

    def test_unexpected_account_or_role(self):
        for response in (['bob'], ['alice', '{}'], ['alice', '{"alice":"developer"}'],
                         ['alice', '{"bob":"owner"}'], ['alice', 'invalid']):
            with self.subTest(response=response), patch.object(npm_owner, 'query', side_effect=response):
                with self.assertRaises(ValueError):
                    npm_owner.check_owner('alice')

    def test_errors_do_not_print_registry_details(self):
        with patch.object(subprocess, 'run', return_value=subprocess.CompletedProcess([], 1, 'private', 'private')) as run:
            with self.assertRaises(ValueError):
                npm_owner.check_owner('--help')
            run.assert_not_called()
            with self.assertRaisesRegex(ValueError, '^npm lookup failed.*connection[.]$'):
                npm_owner.check_owner('alice')


if __name__ == '__main__':
    unittest.main()

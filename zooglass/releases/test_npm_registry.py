"""Exercise public readback and the CLI boundary without contacting npm."""
from base64 import b64encode
from hashlib import sha256, sha512
from io import BytesIO
import json
import os
from pathlib import Path
import subprocess
import tarfile
import unittest
from unittest.mock import patch

import npm_registry as registry


def archive(**changes):
    metadata = {'name': '@zooglass/browser', 'version': '0.1.5', 'publishConfig': {'access': 'public'}}
    raw = json.dumps({**metadata, **changes}).encode()
    output = BytesIO()
    with tarfile.open(fileobj=output, mode='w:gz') as package:
        entry = tarfile.TarInfo('package/package.json')
        entry.size = len(raw)
        package.addfile(entry, BytesIO(raw))
    return output.getvalue()


class RegistryTests(unittest.TestCase):
    def setUp(self):
        self.raw = archive()
        self.path = '/@zooglass/browser/-/browser-0.1.5.tgz'
        self.dist = {'tarball': 'https://registry.npmjs.org' + self.path,
                     'integrity': 'sha512-' + b64encode(sha512(self.raw).digest()).decode()}
        self.record = {'name': '@zooglass/browser', 'version': '0.1.5', 'dist': self.dist}
        self.tags = {'candidate': '0.1.5'}
        self.package = {'name': '@zooglass/browser', 'dist-tags': self.tags,
                        'versions': {'0.1.5': self.record}}

    def test_public_readback(self):
        with patch.object(registry, 'HTTPSConnection') as connection:
            client = connection.return_value
            response = client.getresponse.return_value
            response.status, response.length = 200, 0
            response.read.side_effect = [json.dumps(self.package).encode(), self.raw]
            self.assertEqual(registry.observe('0.1.5', self.raw), (self.tags, True))
            for call in connection.call_args_list:
                self.assertEqual(call.args, ('registry.npmjs.org',))
            self.assertEqual([c.args for c in client.request.call_args_list],
                             [('GET', '/@zooglass%2fbrowser'), ('GET', self.path)])
            self.assertEqual(client.close.call_count, 2)

    def test_only_explicit_package_absence_counts(self):
        with patch.object(registry, 'HTTPSConnection') as connection:
            response = connection.return_value.getresponse.return_value
            response.status, response.read.return_value = 404, b'{"error":"Not found"}'
            self.assertEqual(registry.observe('0.1.5', self.raw), ({}, False))
            response.read.return_value = b'{}'
            for response.status in (404, 302, 401, 500):
                with self.assertRaises(ValueError):
                    registry.observe('0.1.5', self.raw)

    def test_existing_release(self):
        with patch.object(registry, '_get', return_value=json.dumps(self.package)):
            self.assertEqual(registry.observe('0.1.6', self.raw), (self.tags, False))
            with self.assertRaisesRegex(ValueError, 'Newer'):
                registry.observe('0.1.4', self.raw)

    def test_staging_stub_is_metadata_only_and_never_a_tag_target(self):
        stub = {'name': self.record['name'], 'version': '0.0.0-stage', 'stub': True}
        versions = self.package['versions']
        versions['0.0.0-stage'] = stub
        digest = sha256(json.dumps(stub, sort_keys=True).encode()).hexdigest()
        with patch.object(registry, 'STUB_SHA256', digest, create=True), patch.object(
                registry, '_get', side_effect=lambda *_a, **_kw: json.dumps(self.package)):
            self.assertEqual(registry.observe('0.1.6'), (self.tags, False))
            for change in ({'stub': False}, {'scripts': {'install': 'unexpected'}}):
                with patch.dict(stub, change), self.assertRaises(ValueError):
                    registry.observe('0.1.6')
            with patch.dict(self.tags, latest='0.0.0-stage'), self.assertRaises(ValueError):
                registry.observe('0.1.6')
            with patch.dict(versions, {'0.1.6-beta': stub}), self.assertRaises(ValueError):
                registry.observe('0.1.6')
            del versions['0.1.5']
            self.tags.clear()
            with self.assertRaises(ValueError):
                registry.observe('0.1.6')

    def test_reject_other_origins_wrong_hashes_and_changed_bytes(self):
        for field, value in [('tarball', 'https://example.org' + self.path), ('integrity', 'sha512-X')]:
            with patch.dict(self.dist, {field: value}), patch.object(
                    registry, '_get', return_value=json.dumps(self.package)) as get:
                with self.assertRaises(ValueError):
                    registry.observe('0.1.5', self.raw)
                self.assertEqual(get.call_count, 1)
        with patch.object(registry, '_get', side_effect=[json.dumps(self.package), b'wrong']):
            with self.assertRaisesRegex(ValueError, 'archive differs'):
                registry.observe('0.1.5', self.raw)

    def test_no_overrides_from_package(self):
        with patch.object(subprocess, 'run') as run:
            for change in (dict(name='other'), dict(version='0.1.4'), dict(tag='latest'),
                           dict(publishConfig={'registry': 'elsewhere'}), dict(scripts={})):
                with self.assertRaises(ValueError):
                    registry.publish('0.1.5', archive(**change))
            run.assert_not_called()

    def test_unattended_terminal_cannot_start_an_interactive_write(self):
        with patch.object(registry.sys.stdin, 'isatty', return_value=False):
            with self.assertRaisesRegex(ValueError, 'interactive'):
                registry.require_terminal()

    def test_isolated_cli(self):
        def inspect(args, *, cwd, env, **options):
            self.assertEqual((cwd / '.npmrc').read_text(), '@zooglass:registry=https://registry.npmjs.org/\n')
            self.assertIn('--registry=https://registry.npmjs.org/', args)
            self.assertIn('--fetch-retries=0', args)
            self.assertIn('--ignore-scripts', args)
            self.assertIn('--no-progress', args)
            self.assertIs(options['stdout'], registry.sys.stderr)
            self.assertNotIn('stdin', options)
            self.assertNotIn('stderr', options)
            self.assertNotIn('npm_config_registry', env)
            self.assertNotIn('ZOOGLASS_CENTRAL_TOKEN', env)
            if args[1] == 'publish':
                self.assertEqual((cwd / 'browser.tgz').read_bytes(), self.raw)
                self.assertIn('--tag=candidate', args)
                self.assertIn('--access=public', args)
            else:
                self.assertEqual(args[1:5], ['dist-tag', 'add', '@zooglass/browser@0.1.5', 'latest'])

        with patch.dict(os.environ, npm_config_registry='elsewhere', ZOOGLASS_CENTRAL_TOKEN='secret'), \
                patch.object(subprocess, 'run', side_effect=inspect) as run:
            registry.publish('0.1.5', self.raw)
            registry.promote('0.1.5')
            self.assertEqual(run.call_count, 2)
            for call in run.call_args_list:
                self.assertFalse(Path(call.kwargs['cwd']).exists())


if __name__ == '__main__':
    unittest.main()

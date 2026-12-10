"""Isolated Pages evidence joins with fake metadata and retained, real ZIP fixtures."""
from copy import deepcopy
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import Mock, patch
from zipfile import ZipFile

import hosting_qualification as hosting
from release_assets import encoded


class HostingTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.inputs = self.root / 'inputs'; self.inputs.mkdir()
        self.output = self.root / 'output' / 'qualification.json'
        self.repository = 'sproates/zooglass-pages-qualification'
        self.base = 'https://sproates.github.io/zooglass-pages-qualification/'
        self.source = 'a' * 40
        self.meta = {}
        self.recoveries = {}
        self.archives = {}
        self.files = {}
        self.request = {'format': 1, 'repository': self.repository, 'attempts': {}}
        for label in ('a', 'b'):
            files = {'index.html': ('fixture ' + label).encode(), 'documentation/0.1.3/index.html': b'unchanged'}
            if label == 'b': files['documentation/0.1.4/index.html'] = b'new'
            manifest = {'format': 1, 'baseUrl': self.base, 'rendererCommit': self.source,
                        'stage': 'legacy', 'activationSha256': None, 'latestComplete': None,
                        'files': {name: sha256(raw).hexdigest() for name, raw in files.items()}}
            files['site-deployment.json'] = encoded(manifest)
            buffer = BytesIO()
            with ZipFile(buffer, 'w') as zipped:
                for name, raw in files.items(): zipped.writestr(name, raw)
            self.archives[label] = buffer.getvalue()
            self.files[label] = files
        for number, phase in enumerate(hosting.PHASES, 1):
            failed = phase == 'failedB'
            label = 'b' if phase == 'b' else 'a'
            archive_ref = self.write(phase + '-site.zip', self.archives[label])
            observed = {'format': 1, 'purpose': 'isolated-pages-observation', 'baseUrl': self.base,
                        'observedPublicManifestSha256': sha256(self.files[label]['site-deployment.json']).hexdigest(),
                        'files': {name: sha256(raw).hexdigest() for name, raw in self.files[label].items()}}
            self.request['attempts'][phase] = {'runId': number, 'runAttempt': 1,
                'deploymentId': None if failed else 100 + number, 'archive': archive_ref,
                'observation': self.write(phase + '-observation.json', encoded(observed))}
            run = {'id': number, 'run_attempt': 1, 'repository': {'full_name': self.repository},
                'head_repository': {'full_name': self.repository}, 'head_branch': 'main', 'path': hosting.WORKFLOW,
                'head_sha': self.source, 'status': 'completed', 'conclusion': 'failure' if failed else 'success',
                'created_at': f'2026-12-10T0{number}:00:00Z', 'updated_at': f'2026-12-10T0{number}:01:00Z'}
            self.meta[f'/actions/runs/{number}'] = run
            self.meta[f'/actions/runs/{number}/jobs?per_page=100'] = {'total_count': 2, 'jobs': [
                {'name': 'build', 'conclusion': run['conclusion'], 'steps': [{'name': 'Prepare isolated fixture or deliberately fail before upload', 'conclusion': run['conclusion']}]},
                {'name': 'deploy', 'conclusion': 'skipped' if failed else 'success'}]}
            if not failed:
                self.meta[f'/deployments/{100 + number}'] = {'sha': self.source, 'environment': 'github-pages'}
                self.meta[f'/deployments/{100 + number}/statuses?per_page=100'] = [{'state': 'success',
                    'environment_url': self.base, 'log_url': f'https://github.com/{self.repository}/actions/runs/{number}/job/200'}]
                self.recoveries[number] = (self.archives[label], {'sourceCommit': self.source,
                    'archiveSha256': archive_ref['sha256'], 'purpose': 'website-deployment-artifact'},
                    {'id': 300 + number, 'sha256': 'd' * 64})
        self.client = SimpleNamespace(get=lambda repo, path: self.meta[path],
            file_hash=lambda repo, source, path: sha256((hosting.TEMPLATE if repo == self.repository and path == hosting.WORKFLOW else path).encode()).hexdigest(),
            recovery=lambda repo, run: self.recoveries[run], public=lambda repo, path: self.files['a'][path])
        self.path = self.inputs / 'request.json'

    def write(self, name, raw):
        (self.inputs / name).write_bytes(raw)
        return {'path': name, 'sha256': sha256(raw).hexdigest()}

    def qualify(self):
        self.path.write_bytes(encoded(self.request))
        return hosting.qualify(self.path, sha256(self.path.read_bytes()).hexdigest(), self.source,
                               self.output, client=self.client)

    def test_all_four_observed_transitions_bind_to_actual_run_artifacts(self):
        report = self.qualify()
        self.assertEqual(report['status'], 'passed')
        self.assertEqual(report['observations']['a']['archiveSha256'], report['observations']['rollbackA']['archiveSha256'])
        self.assertEqual(hosting.verify_report(self.output, sha256(self.output.read_bytes()).hexdigest(),
                                             self.source, client=self.client), report)

    def test_changed_production_workflow_invalidates_old_qualification(self):
        report = self.qualify()
        identity = hosting.tool_identity(self.source, self.client)
        identity['productionWorkflowSha256'] = '0' * 64
        with self.assertRaisesRegex(ValueError, 'different deployment tools'):
            hosting.validate(report, identity)

    def test_arbitrary_local_archive_cannot_substitute_for_run_artifact(self):
        archive, receipt, artifact = self.recoveries[3]
        self.recoveries[3] = (b'different remotely observed bytes', receipt, artifact)
        with self.assertRaisesRegex(ValueError, 'named run artifact'):
            self.qualify()
        self.assertFalse(self.output.exists())

    def test_wrong_failure_wrong_order_or_missing_deploy_blocks_qualification(self):
        run = self.meta['/actions/runs/2']
        run['conclusion'] = 'cancelled'
        with self.assertRaisesRegex(ValueError, 'outcome differs'): self.qualify()
        run['conclusion'] = 'failure'
        run['created_at'] = '2026-12-10T00:00:00Z'
        with self.assertRaisesRegex(ValueError, 'in order'): self.qualify()
        run['created_at'] = '2026-12-10T02:00:00Z'
        self.meta['/actions/runs/2/jobs?per_page=100']['jobs'][0]['steps'] = []
        with self.assertRaisesRegex(ValueError, 'deliberate'): self.qualify()

    def test_failed_b_or_rollback_that_does_not_restore_exact_a_is_rejected(self):
        self.request['attempts']['failedB']['archive'] = self.request['attempts']['b']['archive']
        self.request['attempts']['failedB']['observation'] = self.request['attempts']['b']['observation']
        with self.assertRaisesRegex(ValueError, 'exact rollback'): self.qualify()

    def test_fixture_relabel_and_missing_evidence_are_rejected(self):
        report = self.qualify()
        altered = deepcopy(report); altered['status'] = 'fixture-passed'
        identity = hosting.tool_identity(self.source, self.client)
        with self.assertRaisesRegex(ValueError, 'fixture-only'): hosting.validate(altered, identity)
        altered = deepcopy(report); altered['observations'].pop('b')
        with self.assertRaisesRegex(ValueError, 'Incomplete'): hosting.validate(altered, identity)


class RecoveryTransportTests(unittest.TestCase):
    def artifact(self):
        buffer = BytesIO()
        with ZipFile(buffer, 'w') as archive:
            archive.writestr('site.zip', b'fixture site bytes')
            archive.writestr('archive-receipt.json', encoded({'fixture': 'receipt'}))
        raw = buffer.getvalue()
        client = Mock()
        client._json.return_value = {'total_count': 1, 'artifacts': [{'id': 12, 'name': 'site-recovery',
            'expired': False, 'workflow_run': {'id': 7}, 'digest': 'sha256:' + sha256(raw).hexdigest()}]}
        client._request.return_value = (200, {}, raw)
        return client, raw

    def test_actual_artifact_digest_and_run_are_required(self):
        client, raw = self.artifact()
        site, receipt, identity = hosting.HostingClient(client).recovery('sproates/fixture', 7)
        self.assertEqual(site, b'fixture site bytes')
        self.assertEqual(identity['id'], 12)
        client._request.return_value = (200, {}, raw + b'changed')
        with self.assertRaisesRegex(ValueError, 'digest differs'):
            hosting.HostingClient(client).recovery('sproates/fixture', 7)
        client._json.return_value['artifacts'][0]['workflow_run']['id'] = 99
        with self.assertRaisesRegex(ValueError, 'another run'):
            hosting.HostingClient(client).recovery('sproates/fixture', 7)

    def test_expanded_archive_is_refused_before_reading_entries(self):
        buffer = BytesIO()
        from zipfile import ZIP_DEFLATED
        with ZipFile(buffer, 'w', compression=ZIP_DEFLATED) as archive:
            archive.writestr('site.zip', b'0' * (hosting.LIMIT + 1))
            archive.writestr('archive-receipt.json', b'{}')
        raw = buffer.getvalue()
        client, _ = self.artifact()
        client._json.return_value['artifacts'][0]['digest'] = 'sha256:' + sha256(raw).hexdigest()
        client._request.return_value = (200, {}, raw)
        with patch.object(hosting.ZipFile, 'read', side_effect=AssertionError('Must reject before allocation')):
            with self.assertRaisesRegex(ValueError, 'Expanded hosting archive'):
                hosting.HostingClient(client).recovery('sproates/fixture', 7)
        with ZipFile(BytesIO(raw)) as archive:
            with self.assertRaisesRegex(ValueError, 'Expanded hosting archive'):
                hosting.qualification_archive(archive)

    def test_extra_actions_artifact_entry_is_not_admitted(self):
        buffer = BytesIO()
        with ZipFile(buffer, 'w') as archive:
            archive.writestr('site.zip', b'site')
            archive.writestr('archive-receipt.json', b'{}')
            archive.writestr('unexpected', b'extra')
        raw = buffer.getvalue()
        client, _ = self.artifact()
        client._json.return_value['artifacts'][0]['digest'] = 'sha256:' + sha256(raw).hexdigest()
        client._request.return_value = (200, {}, raw)
        with self.assertRaisesRegex(ValueError, 'Unexpected Actions recovery contents'):
            hosting.HostingClient(client).recovery('sproates/fixture', 7)

    def test_signed_storage_redirect_receives_no_authorization(self):
        client, raw = self.artifact()
        client._request.return_value = (302, {'location': 'https://fixture.blob.core.windows.net/archive?sig=fixture'}, b'')
        connection = Mock()
        connection.getresponse.return_value.status = 200
        connection.getresponse.return_value.read.return_value = raw
        with patch.object(hosting.http.client, 'HTTPSConnection', return_value=connection):
            hosting.HostingClient(client).recovery('sproates/fixture', 7)
        self.assertEqual(connection.request.call_args.args, ('GET', '/archive?sig=fixture'))
        self.assertEqual(connection.request.call_args.kwargs, {})
        client._request.return_value = (302, {'location': 'https://untrusted.example/archive'}, b'')
        with self.assertRaisesRegex(ValueError, 'storage host'):
            hosting.HostingClient(client).recovery('sproates/fixture', 7)


if __name__ == '__main__':
    unittest.main()

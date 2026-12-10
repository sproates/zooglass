"""Qualify isolated Pages activation/rollback; fixture tests never produce live evidence."""
import base64
from hashlib import sha256
import http.client
from io import BytesIO
from pathlib import Path
import re
from zipfile import ZipFile
from urllib.parse import urlsplit

from admission import decode, pinned, read, require
from github_client import GitHubClient, object_id
from notices import checked_entries
from release_assets import encoded

PRODUCTION = 'sproates/zooglass-website'
WORKFLOW = '.github/workflows/pages.yml'
TEMPLATE = '.github/workflow-templates/pages-qualification.yml'
TOOLS = ('deployment.py', 'deployment_origin.py', 'deployment_qualification.py')
PHASES = ('a', 'failedB', 'b', 'rollbackA')
LIMIT = 16 * 1024 * 1024


def qualification_archive(archive):
    checked_entries(archive)
    entries = archive.infolist()
    require(len(entries) <= 1000 and sum(entry.file_size for entry in entries) <= LIMIT,
            'Expanded hosting archive exceeds qualification bound')


class HostingClient:
    def __init__(self, client=None):
        self.client = client or GitHubClient()

    def get(self, repository, path):
        return self.client._json('GET', 'https://api.github.com/repos/' + repository + path, authenticated=True)

    def file_hash(self, repository, source, path):
        require(re.fullmatch('[0-9a-f]{40}', source) and path in (*TOOLS, WORKFLOW, TEMPLATE), 'Invalid qualification source')
        value = self.get(repository, '/contents/' + path + '?ref=' + source)
        require(value.get('type') == 'file' and value.get('encoding') == 'base64', 'Missing qualification source file')
        return sha256(base64.b64decode(value['content'])).hexdigest()

    def recovery(self, repository, run_id):
        from actions_recovery import read_recovery
        return read_recovery(self.client, repository, run_id, LIMIT)

    def public(self, repository, path):
        connection = http.client.HTTPSConnection('sproates.github.io', timeout=30)
        try:
            connection.request('GET', '/' + repository.split('/')[1] + '/' + path, headers={'Cache-Control': 'no-cache'})
            response = connection.getresponse()
            require(response.status == 200, 'Isolated public observation failed')
            raw = response.read(16 * 1024 * 1024 + 1)
            require(len(raw) <= 16 * 1024 * 1024, 'Isolated response exceeds bound')
            return raw
        finally:
            connection.close()


def tool_identity(source, client):
    return {'workflowSha256': client.file_hash(PRODUCTION, source, TEMPLATE),
            'productionWorkflowSha256': client.file_hash(PRODUCTION, source, WORKFLOW),
            'toolHashes': {name: client.file_hash(PRODUCTION, source, name) for name in TOOLS}}


def validate(value, identity):
    require(set(value) == {'format', 'purpose', 'status', 'repository', 'baseUrl', 'workflowSha256',
                           'productionWorkflowSha256', 'toolHashes', 'requestSha256', 'observations'}
            and type(value['format']) is int and value['format'] == 1
            and value['purpose'] == 'pages-hosting-qualification' and value['status'] == 'passed',
            'Hosting qualification is incomplete or fixture-only')
    repository = value['repository']
    require(isinstance(repository, str) and re.fullmatch(r'sproates/[A-Za-z0-9_.-]+', repository)
            and repository not in (PRODUCTION, 'sproates/zooglass')
            and value['baseUrl'] == 'https://sproates.github.io/' + repository.split('/')[1] + '/',
            'Hosting qualification did not use an isolated site')
    require(value['workflowSha256'] == identity['workflowSha256']
            and value['productionWorkflowSha256'] == identity['productionWorkflowSha256']
            and value['toolHashes'] == identity['toolHashes'],
            'Hosting qualification used different deployment tools')
    require(isinstance(value['requestSha256'], str) and re.fullmatch('[0-9a-f]{64}', value['requestSha256']), 'Invalid qualification request hash')
    observations = value['observations']
    require(isinstance(observations, dict) and set(observations) == set(PHASES), 'Incomplete hosting observations')
    ids = set()
    for phase, item in observations.items():
        require(set(item) == {'runId', 'runAttempt', 'headSha', 'conclusion', 'deploymentId', 'siteManifestSha256',
                             'archiveSha256', 'observedPublicManifestSha256', 'publicObservationSha256', 'recoveryArtifact'}, 'Invalid hosting observation')
        object_id(item['runId'])
        require(item['runId'] not in ids and type(item['runAttempt']) is int and item['runAttempt'] > 0,
                'Repeated or invalid hosting run')
        ids.add(item['runId'])
        require(re.fullmatch('[0-9a-f]{40}', item['headSha'])
                and item['conclusion'] == ('failure' if phase == 'failedB' else 'success'), 'Wrong hosting run outcome')
        require(item['deploymentId'] is None if phase == 'failedB' else type(item['deploymentId']) is int and item['deploymentId'] > 0,
                'Wrong hosting deployment identity')
        for name in ('siteManifestSha256', 'archiveSha256', 'observedPublicManifestSha256', 'publicObservationSha256'):
            require(isinstance(item[name], str) and re.fullmatch('[0-9a-f]{64}', item[name]), 'Invalid hosting evidence hash')
        require(item['siteManifestSha256'] == item['observedPublicManifestSha256'], 'Public hosting observation differs')
        if phase == 'failedB':
            require(item['recoveryArtifact'] is None, 'Failed hosting build cannot produce recovery evidence')
        else:
            artifact = item['recoveryArtifact']
            require(isinstance(artifact, dict) and set(artifact) == {'id', 'sha256'}, 'Missing run recovery artifact')
            object_id(artifact['id'])
            require(isinstance(artifact['sha256'], str) and re.fullmatch('[0-9a-f]{64}', artifact['sha256']), 'Invalid Actions artifact digest')
    for key in ('siteManifestSha256', 'archiveSha256'):
        require(observations['a'][key] == observations['failedB'][key] == observations['rollbackA'][key]
                and observations['b'][key] != observations['a'][key], 'Failure preservation or exact rollback was not demonstrated')
    return value


def reference(base, item):
    require(isinstance(item, dict) and set(item) == {'path', 'sha256'}, 'Invalid hosting evidence reference')
    return pinned(base / item['path'], item['sha256'])


def qualify(request_path, request_pin, production_source, output, *, client=None):
    client = client or HostingClient()
    request_path = Path(request_path)
    request = decode(pinned(request_path, request_pin))
    require(set(request) == {'format', 'repository', 'attempts'} and request['format'] == 1, 'Invalid hosting qualification request')
    repository = request['repository']
    require(isinstance(repository, str) and re.fullmatch(r'sproates/[A-Za-z0-9_.-]+', repository)
            and repository not in (PRODUCTION, 'sproates/zooglass'), 'Expected isolated qualification repository')
    require(set(request['attempts']) == set(PHASES), 'Missing hosting phase')
    identity = tool_identity(production_source, client)
    result = {'format': 1, 'purpose': 'pages-hosting-qualification', 'status': 'passed',
              'repository': repository, 'baseUrl': 'https://sproates.github.io/' + repository.split('/')[1] + '/',
              **identity, 'requestSha256': request_pin, 'observations': {}}
    last_completed = ''
    for phase in PHASES:
        item = request['attempts'][phase]
        require(set(item) == {'runId', 'runAttempt', 'deploymentId', 'archive', 'observation'}, 'Invalid hosting attempt')
        object_id(item['runId'])
        run = client.get(repository, '/actions/runs/' + str(item['runId']))
        expected_outcome = 'failure' if phase == 'failedB' else 'success'
        require(run.get('id') == item['runId'] and run.get('run_attempt') == item['runAttempt']
                and run.get('repository', {}).get('full_name') == repository
                and run.get('head_repository', {}).get('full_name') == repository
                and run.get('head_branch') == 'main' and run.get('path') == WORKFLOW
                and run.get('status') == 'completed' and run.get('conclusion') == expected_outcome,
                'Hosting workflow outcome differs')
        require(isinstance(run.get('created_at'), str) and isinstance(run.get('updated_at'), str)
                and run['created_at'] > last_completed, 'Hosting runs were not performed in order')
        last_completed = run['updated_at']
        source = run['head_sha']
        require(client.file_hash(repository, source, WORKFLOW) == identity['workflowSha256']
                and all(client.file_hash(repository, source, name) == digest for name, digest in identity['toolHashes'].items()),
                'Qualification used another workflow or tool implementation')
        jobs = client.get(repository, '/actions/runs/' + str(item['runId']) + '/jobs?per_page=100')
        require(isinstance(jobs.get('jobs'), list) and jobs.get('total_count') == len(jobs['jobs']) < 100, 'Incomplete hosting job inventory')
        deploy = [job for job in jobs['jobs'] if job.get('name') == 'deploy']
        require(len(deploy) == 1 and deploy[0].get('conclusion') == ('skipped' if phase == 'failedB' else 'success'),
                'Hosting deployment job outcome differs')
        if phase != 'failedB':
            object_id(item['deploymentId'])
            deployment = client.get(repository, '/deployments/' + str(item['deploymentId']))
            statuses = client.get(repository, '/deployments/' + str(item['deploymentId']) + '/statuses?per_page=100')
            require(deployment.get('sha') == source and deployment.get('environment') == 'github-pages'
                    and isinstance(statuses, list) and any(status.get('state') == 'success'
                        and status.get('environment_url') == result['baseUrl']
                        and re.fullmatch('https://github.com/' + re.escape(repository) + '/actions/runs/'
                            + str(item['runId']) + '/job/[0-9]+', status.get('log_url', '')) for status in statuses),
                    'Hosting deployment lacks a matching Pages success')
        else:
            require(item['deploymentId'] is None, 'Failed build must not have a deployment')
        archive_raw = reference(request_path.parent, item['archive'])
        recovery = None
        if phase != 'failedB':
            remote_archive, receipt, recovery = client.recovery(repository, item['runId'])
            require(remote_archive == archive_raw and receipt.get('sourceCommit') == source
                    and receipt.get('archiveSha256') == item['archive']['sha256']
                    and receipt.get('purpose') == 'website-deployment-artifact',
                    'Qualification archive is not the named run artifact')
        else:
            build = [job for job in jobs['jobs'] if job.get('name') == 'build']
            require(len(build) == 1 and build[0].get('conclusion') == 'failure'
                    and any(step.get('name') == 'Prepare isolated fixture or deliberately fail before upload'
                        and step.get('conclusion') == 'failure' for step in build[0].get('steps', [])),
                    'Failed B was not the deliberate pre-upload failure')
        with ZipFile(BytesIO(archive_raw)) as archive:
            qualification_archive(archive)
            files = {name: archive.read(name) for name in archive.namelist()}
        manifest_raw = files['site-deployment.json']
        manifest = decode(manifest_raw)
        require(manifest['baseUrl'] == result['baseUrl'] and manifest['stage'] == 'legacy'
                and manifest['activationSha256'] is None and manifest['latestComplete'] is None,
                'Expected isolated fixture artifact')
        actual = {name: sha256(raw).hexdigest() for name, raw in files.items()}
        require(actual == manifest['files'] | {'site-deployment.json': sha256(manifest_raw).hexdigest()}, 'Hosting artifact inventory differs')
        observed = decode(reference(request_path.parent, item['observation']))
        require(observed == {'format': 1, 'purpose': 'isolated-pages-observation', 'baseUrl': result['baseUrl'],
                            'observedPublicManifestSha256': sha256(manifest_raw).hexdigest(), 'files': actual},
                'Retained hosting HTTP observation differs')
        result['observations'][phase] = {'runId': item['runId'], 'runAttempt': item['runAttempt'],
            'headSha': source, 'conclusion': expected_outcome, 'deploymentId': item['deploymentId'],
            'siteManifestSha256': sha256(manifest_raw).hexdigest(), 'archiveSha256': item['archive']['sha256'],
            'observedPublicManifestSha256': observed['observedPublicManifestSha256'],
            'publicObservationSha256': item['observation']['sha256'], 'recoveryArtifact': recovery}
    validate(result, identity)
    require(all(sha256(client.public(repository, name)).hexdigest() == digest for name, digest in actual.items()),
            'Restored isolated site no longer matches A')
    output = Path(output)
    require(not output.resolve().is_relative_to(request_path.parent.resolve()), 'Keep qualification output separate from input evidence')
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open('xb') as stream:
        stream.write(encoded(result))
    return result


def verify_report(path, pin, production_source, *, client=None):
    client = client or HostingClient()
    value = decode(pinned(Path(path), pin))
    return validate(value, tool_identity(production_source, client))

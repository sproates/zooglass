"""Bind retained website artifacts to observed successful GitHub Pages deployments."""
from pathlib import Path
import re
from io import BytesIO
from hashlib import sha256, file_digest
from zipfile import ZipFile
from actions_recovery import read_recovery
from notices import checked_entries

from admission import decode, pinned, require
from github_client import GitHubClient, object_id

REPOSITORY = 'sproates/zooglass-website'
API = 'https://api.github.com/repos/' + REPOSITORY
WORKFLOW = '.github/workflows/pages.yml'


class PagesEvidenceClient:
    def __init__(self, client=None):
        self.client = client or GitHubClient()

    def run(self, identifier):
        return self.client._json('GET', API + '/actions/runs/' + object_id(identifier), authenticated=False)

    def deployment(self, identifier):
        return self.client._json('GET', API + '/deployments/' + object_id(identifier), authenticated=False)

    def statuses(self, identifier):
        return self.client._json('GET', API + '/deployments/' + object_id(identifier) + '/statuses?per_page=100', authenticated=False)

    def jobs(self, identifier):
        return self.client._json('GET', API + '/actions/runs/' + object_id(identifier) + '/jobs?per_page=100', authenticated=False)

    def recovery(self, identifier):
        return read_recovery(self.client, REPOSITORY, identifier, 256 * 1024 * 1024)


def verify_deployment(receipt_path, receipt_pin, run_id, deployment_id, site_pin, activation_pin,
                      stage, latest, *, client=None):
    client = client or PagesEvidenceClient()
    receipt = decode(pinned(Path(receipt_path), receipt_pin))
    require(set(receipt) == {'format', 'purpose', 'sourceCommit', 'contentSourceCommit', 'archiveSha256',
                            'siteManifestSha256', 'activationSha256', 'stage', 'latestComplete'}
            and type(receipt['format']) is int and receipt['format'] == 1 and receipt['purpose'] == 'website-deployment-artifact',
            'Invalid Pages artifact receipt')
    for name in ('sourceCommit', 'contentSourceCommit'):
        require(isinstance(receipt[name], str) and re.fullmatch('[0-9a-f]{40}', receipt[name]), 'Invalid Pages source')
    require(isinstance(receipt['archiveSha256'], str) and re.fullmatch('[0-9a-f]{64}', receipt['archiveSha256']), 'Invalid Pages archive hash')
    require(receipt['siteManifestSha256'] == site_pin and receipt['activationSha256'] == activation_pin
            and receipt['stage'] == stage and receipt['latestComplete'] == latest, 'Pages receipt belongs to another site')
    object_id(run_id)
    object_id(deployment_id)
    run = client.run(run_id)
    require(run.get('id') == run_id and run.get('status') == 'completed' and run.get('conclusion') == 'success'
            and run.get('repository', {}).get('full_name') == REPOSITORY and run.get('path') == WORKFLOW
            and run.get('head_branch') == 'main' and run.get('head_sha') == receipt['sourceCommit'],
            'Pages workflow has not successfully deployed the expected source')
    jobs = client.jobs(run_id)
    require(isinstance(jobs.get('jobs'), list) and jobs.get('total_count') == len(jobs['jobs']) < 100,
            'Incomplete Pages job inventory')
    deployed = [job for job in jobs['jobs'] if job.get('name') == 'deploy']
    require(len(deployed) == 1 and deployed[0].get('conclusion') == 'success', 'Pages deployment job did not succeed')
    archive_raw, observed_receipt, artifact = client.recovery(run_id)
    require(observed_receipt == receipt and sha256(archive_raw).hexdigest() == receipt['archiveSha256'],
            'Pages receipt is not bound to the actual run artifact')
    with ZipFile(BytesIO(archive_raw)) as archive:
        checked_entries(archive)
        require(sum(entry.file_size for entry in archive.infolist()) <= 256 * 1024 * 1024, 'Expanded Pages archive exceeds bound')
        manifest_raw = archive.read('site-deployment.json')
        require(sha256(manifest_raw).hexdigest() == site_pin, 'Actual run site manifest differs')
        manifest = decode(manifest_raw)
        require(set(archive.namelist()) == set(manifest['files']) | {'site-deployment.json'}, 'Actual run site inventory differs')
        for name, digest in manifest['files'].items():
            with archive.open(name) as stream:
                require(file_digest(stream, 'sha256').hexdigest() == digest, 'Actual run site file differs')
    deployment = client.deployment(deployment_id)
    require(deployment.get('id') == deployment_id and deployment.get('sha') == run['head_sha']
            and deployment.get('ref') == 'main' and deployment.get('environment') == 'github-pages',
            'Pages deployment identity differs')
    statuses = client.statuses(deployment_id)
    require(isinstance(statuses, list) and bool(statuses) and len(statuses) <= 100, 'Missing Pages deployment status')
    status = statuses[0]
    prefix = 'https://github.com/' + REPOSITORY + '/actions/runs/' + str(run_id) + '/job/'
    require(status.get('state') == 'success' and status.get('environment_url') in ('https://zooglass.io/', 'http://zooglass.io/')
            and isinstance(status.get('log_url'), str) and status['log_url'].startswith(prefix)
            and status['log_url'][len(prefix):].isdigit(), 'Pages success does not belong to the expected run')
    return {'repository': REPOSITORY, 'runId': run_id, 'deploymentId': deployment_id,
            'receiptSha256': receipt_pin, 'recoveryArtifact': artifact, 'archiveSha256': receipt['archiveSha256'],
            'sourceCommit': receipt['sourceCommit'], 'contentSourceCommit': receipt['contentSourceCommit']}

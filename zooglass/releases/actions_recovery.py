"""Download and bind a bounded recovery artifact to its actual Actions run."""
from hashlib import sha256
import http.client
from io import BytesIO
import re
from urllib.parse import urlsplit
from zipfile import ZipFile

from admission import decode, require
from github_client import object_id
from notices import checked_entries


def read_recovery(client, repository, run_id, limit):
    require(isinstance(repository, str) and re.fullmatch(r'sproates/[A-Za-z0-9_.-]+', repository), 'Unexpected recovery repository')
    object_id(run_id)
    require(type(limit) is int and 0 < limit <= 512 * 1024 * 1024, 'Invalid recovery size bound')
    listing = client._json('GET', 'https://api.github.com/repos/' + repository + '/actions/runs/' + str(run_id) + '/artifacts?per_page=100', authenticated=True)
    require(isinstance(listing.get('artifacts'), list)
            and listing.get('total_count') == len(listing['artifacts']) < 100, 'Incomplete recovery artifact listing')
    matches = [item for item in listing['artifacts'] if item.get('name') == 'site-recovery']
    require(len(matches) == 1 and matches[0].get('expired') is False, 'Qualification recovery artifact unavailable')
    artifact = matches[0]
    object_id(artifact.get('id'))
    require(artifact.get('workflow_run', {}).get('id') == run_id, 'Actions artifact belongs to another run')
    expected = artifact.get('digest', '')
    require(isinstance(expected, str) and re.fullmatch('sha256:[0-9a-f]{64}', expected), 'Missing independent Actions artifact digest')
    url = 'https://api.github.com/repos/' + repository + '/actions/artifacts/' + str(artifact['id']) + '/zip'
    # The API response is authenticated. Its signed storage redirect never receives credentials.
    _, headers, raw = client._request('GET', url, expected=(200, 302), limit=limit)
    if 'location' in headers:
        parsed = urlsplit(headers['location'])
        require(parsed.scheme == 'https' and parsed.username is None and parsed.port in (None, 443)
                and parsed.hostname is not None and any(parsed.hostname.endswith(suffix) for suffix in
                ('.blob.core.windows.net', '.actions.githubusercontent.com', '.githubusercontent.com')),
                'Unexpected Actions artifact storage host')
        connection = http.client.HTTPSConnection(parsed.hostname, timeout=30)
        try:
            connection.request('GET', parsed.path + ('?' + parsed.query if parsed.query else ''))
            response = connection.getresponse()
            require(response.status == 200, 'Actions artifact download failed')
            raw = response.read(limit + 1)
        finally:
            connection.close()
    require(len(raw) <= limit and sha256(raw).hexdigest() == expected.removeprefix('sha256:'),
            'Actions recovery artifact digest differs')
    with ZipFile(BytesIO(raw)) as archive:
        checked_entries(archive)
        require(sum(entry.file_size for entry in archive.infolist()) <= limit,
                'Expanded hosting archive exceeds qualification bound')
        require(set(archive.namelist()) == {'site.zip', 'archive-receipt.json'}, 'Unexpected Actions recovery contents')
        return archive.read('site.zip'), decode(archive.read('archive-receipt.json')), {
            'id': artifact['id'], 'sha256': expected.removeprefix('sha256:')}


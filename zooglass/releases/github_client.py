"""Bounded GitHub release operations for sproates/zooglass; no mutation retries."""
import http.client
import json
import math
import os
import re
import time
from urllib.parse import quote, urlencode, urlsplit

REPOSITORY = 'sproates/zooglass'
API = 'https://api.github.com/repos/' + REPOSITORY
UPLOADS = 'https://uploads.github.com/repos/' + REPOSITORY
MAX_JSON = 4 * 1024 * 1024
MAX_ASSET = 512 * 1024 * 1024
DOWNLOAD_HOSTS = {'release-assets.githubusercontent.com', 'objects.githubusercontent.com'}


class GitHubError(ValueError):
    """Sanitised errors deliberately exclude response bodies, tokens and signed URLs."""


def require(condition, message):
    if not condition:
        raise GitHubError(message)


def observe_after_write(read, pending, description):
    """Allow five reads for an acknowledged write to become visible.

    Only the caller's known stale state permits another read. Conflicts return
    immediately for normal validation; transport errors propagate. This never
    repeats a write or reconciles an ambiguous write response.
    """
    for attempt in range(5):
        observed = read()
        if not pending(observed):
            return observed
        if attempt < 4:
            time.sleep(1)
    raise GitHubError(description + ' not visible after five observations; retain journal and inspect before resuming')


def asset_name(value):
    require(isinstance(value, str) and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{0,179}', value),
            'Invalid release asset name')
    return value


def tag_name(value):
    require(isinstance(value, str) and re.fullmatch(r'v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)', value),
            'Expected a stable version tag')
    return value


def object_id(value):
    require(type(value) is int and 0 < value < 2**63, 'Invalid GitHub object ID')
    return str(value)


def commit_id(value):
    require(isinstance(value, str) and re.fullmatch('[0-9a-f]{40}', value), 'Invalid Git commit')
    return value


def _https_request(method, url, headers, body, timeout, limit):
    parsed = urlsplit(url)
    require(parsed.scheme == 'https' and parsed.netloc in
            {'api.github.com', 'uploads.github.com', 'github.com'} | DOWNLOAD_HOSTS
            and not parsed.fragment, 'Unexpected GitHub transport URL')
    connection = http.client.HTTPSConnection(parsed.netloc, timeout=timeout)
    try:
        path = parsed.path + ('?' + parsed.query if parsed.query else '')
        connection.request(method, path, body=body, headers=headers)
        response = connection.getresponse()
        data = response.read(limit + 1)
        require(len(data) <= limit, 'GitHub response exceeds size bound')
        return response.status, dict(response.getheaders()), data
    finally:
        connection.close()


class GitHubClient:
    def __init__(self, *, token_env='ZOOGLASS_GITHUB_TOKEN', transport=None, timeout=30):
        require(type(timeout) in (int, float) and math.isfinite(timeout) and 0 < timeout <= 120,
                'GitHub timeout must be between zero and 120 seconds')
        self.token_env = token_env
        self.transport = transport or _https_request
        self.timeout = timeout

    def _request(self, method, url, *, data=None, authenticated=True, binary=False,
                 expected=(200,), limit=MAX_JSON):
        headers = {'User-Agent': 'ZooGlass-release', 'X-GitHub-Api-Version': '2026-03-10',
                   'Accept': 'application/octet-stream' if binary else 'application/vnd.github+json'}
        if authenticated:
            require(urlsplit(url).netloc in ('api.github.com', 'uploads.github.com'),
                    'Authentication is restricted to GitHub API hosts')
            token = os.environ.get(self.token_env, '')
            require(isinstance(token, str) and re.fullmatch(r'[A-Za-z0-9_]{1,8192}', token),
                    'Set a valid GitHub token in the credential environment')
            headers['Authorization'] = 'Bearer ' + token
        body = data
        if isinstance(data, dict):
            body = json.dumps(data).encode()
            headers['Content-Type'] = 'application/json'
        elif data is not None:
            require(isinstance(data, bytes) and 0 < len(data) <= MAX_ASSET, 'Invalid upload bytes')
            headers['Content-Type'] = 'application/octet-stream'
        try:
            status, response_headers, raw = self.transport(method, url, headers, body, self.timeout, limit)
        except (OSError, http.client.HTTPException, TimeoutError):
            raise GitHubError('GitHub transport failed; reconcile any attempted mutation') from None
        require(isinstance(raw, bytes) and len(raw) <= limit, 'GitHub response exceeds size bound')
        require(status in expected, 'GitHub HTTP status ' + str(status) + '; inspect before retrying a mutation')
        return status, {key.lower(): value for key, value in response_headers.items()}, raw

    def _json(self, method, url, *, data=None, expected=(200,), authenticated=True):
        status, _, raw = self._request(method, url, data=data, expected=expected, authenticated=authenticated)
        if status == 404:
            return None
        try:
            value = json.loads(raw)
        except (ValueError, UnicodeError):
            raise GitHubError('Invalid GitHub JSON response') from None
        require(isinstance(value, (dict, list)), 'Unexpected GitHub JSON response')
        return value

    def _writer(self):
        value = self._json('GET', 'https://api.github.com/user')
        require(isinstance(value, dict) and value.get('login') == 'sproates',
                'GitHub mutations require the sproates account')

    def _pages(self, path, *, authenticated=True):
        result = []
        for page in range(1, 21):
            value = self._json('GET', API + path + '?' + urlencode({'per_page': 100, 'page': page}),
                               authenticated=authenticated)
            require(isinstance(value, list) and len(value) <= 100, 'Invalid GitHub result page')
            result.extend(value)
            if len(value) < 100:
                return result
        raise GitHubError('GitHub pagination exceeds bound')

    def _get_tag(self, tag, authenticated):
        value = self._json('GET', API + '/git/ref/tags/' + tag_name(tag), expected=(200, 404), authenticated=authenticated)
        if value is None:
            return None
        require(isinstance(value, dict) and value.get('ref') == 'refs/tags/' + tag, 'Unexpected tag reference')
        obj = value.get('object')
        for _ in range(5):
            require(isinstance(obj, dict), 'Invalid tag object')
            sha = commit_id(obj.get('sha'))
            if obj.get('type') == 'commit':
                return sha
            require(obj.get('type') == 'tag', 'Tag does not resolve to a commit')
            value = self._json('GET', API + '/git/tags/' + sha, authenticated=authenticated)
            require(isinstance(value, dict) and value.get('sha') == sha, 'Annotated tag identity differs')
            obj = value.get('object')
        raise GitHubError('Annotated tag chain exceeds bound')

    def get_tag(self, tag):
        return self._get_tag(tag, True)

    def get_public_tag(self, tag):
        return self._get_tag(tag, False)

    def get_public_release(self, tag):
        return self._json('GET', API + '/releases/tags/' + tag_name(tag),
                          expected=(200, 404), authenticated=False)

    def get_latest(self):
        return self._json('GET', API + '/releases/latest', expected=(200, 404), authenticated=False)

    def promote_latest(self, release_id):
        release_id = object_id(release_id)
        self._writer()
        return self._json('PATCH', API + '/releases/' + release_id, data={'make_latest': 'true'})

    def edit_release_body(self, release_id, tag, body):
        release_id = object_id(release_id)
        tag = tag_name(tag)
        # Match gh release edit: omitting tag_name can detach the release's tag.
        require(isinstance(body, str) and 0 < len(body.encode('utf-8')) <= MAX_JSON,
                'Invalid editorial release body')
        self._writer()
        return self._json('PATCH', API + '/releases/' + release_id, data={'tag_name': tag, 'body': body})

    def create_tag(self, tag, commit):
        tag, commit = tag_name(tag), commit_id(commit)
        self._writer()
        return self._json('POST', API + '/git/refs', data={'ref': 'refs/tags/' + tag, 'sha': commit}, expected=(201,))

    def find_release(self, tag):
        tag_name(tag)
        releases = self._pages('/releases')
        require(all(isinstance(item, dict) and isinstance(item.get('tag_name'), str) for item in releases),
                'Invalid GitHub release listing')
        found = [item for item in releases if item['tag_name'] == tag]
        require(len(found) <= 1, 'Conflicting releases for the version tag')
        return found[0] if found else None

    def get_release(self, release_id):
        return self._json('GET', API + '/releases/' + object_id(release_id))

    def create_draft(self, tag, commit, title, body):
        tag, commit = tag_name(tag), commit_id(commit)
        require(isinstance(title, str) and 0 < len(title) <= 256
                and isinstance(body, str) and len(body.encode()) <= MAX_JSON, 'Invalid release text')
        self._writer()
        return self._json('POST', API + '/releases', expected=(201,), data={
            'tag_name': tag, 'target_commitish': commit, 'name': title, 'body': body,
            'draft': True, 'prerelease': False, 'make_latest': 'false', 'generate_release_notes': False})

    def publish_release(self, release_id):
        release_id = object_id(release_id)
        self._writer()
        return self._json('PATCH', API + '/releases/' + release_id,
                          data={'draft': False, 'make_latest': 'false'})

    def list_assets(self, release_id):
        return self._pages('/releases/' + object_id(release_id) + '/assets')

    def list_public_assets(self, release_id):
        return self._pages('/releases/' + object_id(release_id) + '/assets', authenticated=False)

    def upload_asset(self, release_id, name, data):
        release_id, name = object_id(release_id), asset_name(name)
        require(isinstance(data, bytes) and 0 < len(data) <= MAX_ASSET, 'Invalid release asset bytes')
        self._writer()
        _, _, raw = self._request('POST', UPLOADS + '/releases/' + release_id + '/assets?name=' + quote(name),
                                  data=data, expected=(201,))
        try:
            result = json.loads(raw)
        except (ValueError, UnicodeError):
            raise GitHubError('Invalid upload response; reconcile the attempted upload') from None
        require(isinstance(result, dict), 'Invalid upload response')
        return result

    def _download(self, url, authenticated):
        for _ in range(4):
            status, headers, raw = self._request('GET', url, authenticated=authenticated, binary=True,
                                                expected=(200, 302), limit=MAX_ASSET)
            if status == 200:
                return raw
            url = headers.get('location', '')
            parsed = urlsplit(url)
            require(parsed.scheme == 'https' and parsed.netloc in DOWNLOAD_HOSTS
                    and not parsed.fragment, 'Unexpected release asset redirect')
            authenticated = False  # Signed asset URLs never receive the GitHub token.
        raise GitHubError('Release asset redirect count exceeds bound')

    def download_asset(self, asset_id):
        return self._download(API + '/releases/assets/' + object_id(asset_id), True)

    def download_public_asset(self, tag, name):
        return self._download('https://github.com/' + REPOSITORY + '/releases/download/'
                              + tag_name(tag) + '/' + asset_name(name), False)

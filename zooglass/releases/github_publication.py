"""Durable draft/assets operations for one pinned coordinated release.

The caller must first bind these assets to admitted release evidence. This adapter
has no approval bypass, replacement, deletion or latest-promotion operation.
"""
from contextlib import contextmanager
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import stat

from release_page import expected_body
from candidate import common_version
from compatibility_manifest import check_pin, digest
from github_client import GitHubClient, REPOSITORY, MAX_ASSET, asset_name, object_id, observe_after_write

def require(condition, message):
    if not condition:
        raise ValueError(message)


def read_bytes(path, limit):
    require(stat.S_ISREG(path.lstat().st_mode) and path.stat().st_size <= limit,
            'Expected a bounded regular GitHub publication input')
    with path.open('rb') as stream:
        raw = stream.read(limit + 1)
    require(len(raw) <= limit, 'GitHub publication input exceeds size bound')
    return raw


def read_json(path):
    def unique(pairs):
        value = {}
        for key, item in pairs:
            require(key not in value, 'Duplicate publication field')
            value[key] = item
        return value
    value = json.loads(read_bytes(path, 4 * 1024 * 1024), object_pairs_hook=unique)
    require(isinstance(value, dict), 'Invalid GitHub publication record')
    return value


def sync_directory(path):
    descriptor = os.open(path, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def durable_directory(path):
    # Also sync existing ancestors after an earlier interrupted/fsync-failed call.
    for directory in reversed((path, *path.parents)):
        directory.mkdir(exist_ok=True)
        sync_directory(directory.parent)
    sync_directory(path)


def write_new(path, value):
    with path.open('x') as output:
        json.dump(value, output, indent=2, sort_keys=True)
        output.write('\n')
        output.flush()
        os.fsync(output.fileno())
    sync_directory(path.parent)


@contextmanager
def promotion_lock(journal):
    # All release journals share this parent, so different versions cannot promote concurrently.
    durable_directory(journal)
    lock = journal.parent / '.latest-promotion.lock'
    with lock.open('x') as stream:
        stream.write('Inspect interrupted latest promotion before removing this lock.\n')
    try:
        yield
    finally:
        lock.unlink()


def verify_local(assets, pin, *, browser=False):
    check_pin(pin)
    require(assets.is_dir() and not assets.is_symlink(), 'Expected regular prepared asset directory')
    manifest_path = assets / 'manifest.json'
    value = read_json(manifest_path)
    require(digest(manifest_path) == pin, 'Prepared asset manifest differs from pin')
    require(set(value) == {'format', 'version', 'sourceCommit', 'packageSha256', 'releaseNotesSha256', 'files'}
            and type(value['format']) is int and value['format'] == (2 if browser else 1), 'Invalid prepared asset manifest')
    require((common_version(value['version']) != '0.1.4') == browser, 'Browser publication is not enabled')
    require(isinstance(value['sourceCommit'], str) and re.fullmatch('[0-9a-f]{40}', value['sourceCommit']),
            'Invalid release source commit')
    check_pin(value['packageSha256'])
    check_pin(value['releaseNotesSha256'])
    files = value['files']
    require(isinstance(files, dict) and 1 <= len(files) <= 64
            and {'release-notes.md', 'release-index.json'} <= files.keys(), 'Invalid release asset inventory')
    require({path.name for path in assets.iterdir()} == set(files) | {'manifest.json'},
            'Unexpected prepared asset inventory')
    for name, info in files.items():
        asset_name(name)
        require(name != 'manifest.json' and isinstance(info, dict) and set(info) == {'sha256', 'size'},
                'Invalid release asset entry')
        check_pin(info['sha256'])
        require(type(info['size']) is int and 0 < info['size'] <= MAX_ASSET, 'Invalid release asset size')
        path = assets / name
        require(stat.S_ISREG(path.lstat().st_mode) and path.stat().st_size == info['size']
                and digest(path) == info['sha256'], 'Prepared release asset bytes differ')
    require(files['release-notes.md']['sha256'] == value['releaseNotesSha256'], 'Release notes identity differs')
    return value


class GitHubPublication:
    def __init__(self, assets, manifest_sha256, journal, *, client=None, browser=False):
        supplied = Path(assets).absolute()
        require(not supplied.is_symlink(), 'Symlink asset directory')
        self.assets = supplied.resolve()
        self.manifest_pin = manifest_sha256
        self.browser = browser
        self.manifest = verify_local(self.assets, manifest_sha256, browser=browser)
        self.journal = Path(journal).absolute()
        require(not self.journal.is_symlink(), 'Symlink publication journal')
        self.journal = self.journal.resolve()
        require(not self.journal.is_relative_to(self.assets) and not self.assets.is_relative_to(self.journal),
                'GitHub journal must be separate from prepared assets')
        self.client = client or GitHubClient()
        self.tag = 'v' + self.manifest['version']
        self.title = 'ZooGlass ' + self.manifest['version']
        notes = read_bytes(self.assets / 'release-notes.md', 4 * 1024 * 1024)
        require(sha256(notes).hexdigest() == self.manifest['releaseNotesSha256'], 'Release notes changed')
        self.body = notes.decode('utf-8')
        self.identity = {'format': 1, 'purpose': 'coordinated-github-publication',
                         'repository': REPOSITORY, 'tag': self.tag,
                         'sourceCommit': self.manifest['sourceCommit'],
                         'packageSha256': self.manifest['packageSha256'],
                         'assetsManifestSha256': manifest_sha256}

    @contextmanager
    def _locked(self):
        require(verify_local(self.assets, self.manifest_pin, browser=self.browser) == self.manifest, 'Prepared assets changed')
        durable_directory(self.journal)
        lock = self.journal / '.lock'
        try:
            with lock.open('x') as output:
                output.write('Inspect interrupted publication before removing this lock.\n')
        except FileExistsError:
            raise ValueError('GitHub publication locked; inspect the previous command') from None
        try:
            identity = self.journal / 'release.json'
            if identity.exists() or identity.is_symlink():
                require(read_json(identity) == self.identity, 'GitHub journal belongs to another release')
            else:
                require({path.name for path in self.journal.iterdir()} == {'.lock'}, 'Nonempty GitHub journal')
                write_new(identity, self.identity)
            yield
        finally:
            lock.unlink()

    def _record(self, name, value):
        path = self.journal / (name + '.json')
        if path.exists() or path.is_symlink():
            require(read_json(path) == value, 'GitHub journal observation conflicts: ' + name)
        else:
            write_new(path, value)

    def _intent(self, name, value):
        path = self.journal / (name + '.intent.json')
        if path.exists() or path.is_symlink():
            require(read_json(path) == value, 'GitHub mutation intent differs')
            raise ValueError('Ambiguous GitHub mutation; inspect and reconcile before any retry: ' + name)
        write_new(path, value)

    def _check_intent(self, name, value):
        path = self.journal / (name + '.intent.json')
        if path.exists() or path.is_symlink():
            require(read_json(path) == value, 'GitHub mutation intent differs')

    def _tag(self, *, create=False):
        expected = {'tag': self.tag, 'sourceCommit': self.manifest['sourceCommit']}
        self._check_intent('tag', expected)
        observed = self.client.get_tag(self.tag)
        if observed is None and create:
            require(not (self.journal / 'tag.result.json').exists(), 'Previously observed tag disappeared')
            self._intent('tag', expected)
            self.client.create_tag(self.tag, expected['sourceCommit'])
            observed = self.client.get_tag(self.tag)
        require(observed == expected['sourceCommit'], 'GitHub tag does not resolve to the release source')
        self._record('tag.result', expected)

    def _release(self, value, draft, body=None):
        require(isinstance(value, dict), 'Missing GitHub release')
        object_id(value.get('id'))
        require(not draft or body is None, 'Editorial revisions apply only to published releases')
        expected = expected_body(value, self.body, self.manifest, self.manifest_pin, body)
        require(value.get('tag_name') == self.tag and value.get('name') == self.title
                and value.get('body') == expected and value.get('draft') is draft
                and value.get('prerelease') is False, 'GitHub release metadata differs')
        return value['id']

    def _draft_identity(self):
        return {'tag': self.tag, 'sourceCommit': self.manifest['sourceCommit'],
                'title': self.title, 'releaseNotesSha256': self.manifest['releaseNotesSha256']}

    def _draft(self):
        expected = self._draft_identity()
        self._check_intent('draft', expected)
        release = self.client.find_release(self.tag)
        if release is None:
            require(not (self.journal / 'draft.result.json').exists(), 'Previously observed draft disappeared')
            self._intent('draft', expected)
            self.client.create_draft(self.tag, self.manifest['sourceCommit'], self.title, self.body)
            release = observe_after_write(lambda: self.client.find_release(self.tag),
                                          lambda value: value is None, 'New GitHub draft')
        release_id = self._release(release, True)
        self._record('draft.result', {'releaseId': release_id, **expected})
        return release_id

    def _assets(self, release_id):
        rows = self.client.list_assets(release_id)
        require(isinstance(rows, list) and len(rows) <= 64, 'Invalid remote asset inventory')
        found, ids = {}, set()
        for row in rows:
            require(isinstance(row, dict), 'Invalid remote asset')
            name = asset_name(row.get('name'))
            object_id(row.get('id'))
            require(name not in found and row['id'] not in ids and name in self.manifest['files'],
                    'Unexpected or duplicate remote asset')
            found[name] = {key: row.get(key) for key in ('id', 'name', 'state', 'size')}
            ids.add(row['id'])
        return found

    def _asset(self, release_id, name, row):
        expected = self.manifest['files'][name]
        self._check_intent('asset-' + name, {'releaseId': release_id, 'name': name, **expected})
        require(row.get('state') == 'uploaded' and type(row.get('size')) is int
                and row['size'] == expected['size'], 'Remote asset is incomplete or has another size')
        data = self.client.download_asset(row['id'])
        require(isinstance(data, bytes) and len(data) == expected['size']
                and sha256(data).hexdigest() == expected['sha256'], 'Remote asset bytes differ')
        observed = {'releaseId': release_id, 'id': row['id'], **expected}
        self._record('asset-' + name + '.result', observed)
        return {'id': row['id'], **expected}

    def _verify(self, draft, body=None):
        self._tag()
        release = self.client.find_release(self.tag)
        release_id = self._release(release, draft, body)
        self._check_intent('draft', self._draft_identity())
        require(read_json(self.journal / 'draft.result.json') == {'releaseId': release_id, **self._draft_identity()},
                'GitHub release identity changed')
        assets = self._assets(release_id)
        require(set(assets) == set(self.manifest['files']), 'Missing GitHub release assets')
        result = {name: self._asset(release_id, name, row) for name, row in sorted(assets.items())}
        # Inspect identity again after downloading: the draft may have been edited.
        self._tag()
        require(self._release(self.client.get_release(release_id), draft, body) == release_id,
                'GitHub release changed during verification')
        require(self._assets(release_id) == assets, 'GitHub asset inventory changed during verification')
        require(verify_local(self.assets, self.manifest_pin, browser=self.browser) == self.manifest, 'Prepared assets changed')
        return {'repository': REPOSITORY, 'releaseId': release_id, 'tag': self.tag,
                'sourceCommit': self.manifest['sourceCommit'], 'packageSha256': self.manifest['packageSha256'],
                'assetsManifestSha256': self.manifest_pin, 'assets': result, 'draft': draft}

    def prepare_draft(self):
        with self._locked():
            self._tag(create=True)
            release_id = self._draft()
            assets = self._assets(release_id)
            # Reject conflicting existing bytes before uploading any missing asset.
            for name, row in assets.items():
                self._asset(release_id, name, row)
            for name, expected in sorted(self.manifest['files'].items()):
                intent = {'releaseId': release_id, 'name': name, **expected}
                self._check_intent('asset-' + name, intent)
                if name not in assets:
                    require(not (self.journal / ('asset-' + name + '.result.json')).exists(),
                            'Previously verified asset disappeared')
                    data = read_bytes(self.assets / name, MAX_ASSET)
                    require(len(data) == expected['size'] and sha256(data).hexdigest() == expected['sha256'],
                            'Prepared upload bytes changed')
                    self._intent('asset-' + name, intent)
                    self.client.upload_asset(release_id, name, data)
                    assets = self._assets(release_id)
                    require(name in assets, 'Uploaded asset is not observable; reconcile before retrying')
                self._asset(release_id, name, assets[name])
            receipt = self._verify(True)
            self._record('draft-verified', receipt)
            return receipt

    def verify_draft(self):
        with self._locked():
            return self._verify(True)

    def publish(self, *, registry_check=None):
        """Caller must gate this with actual Central public verification and approval."""
        with self._locked():
            expected = {'assetsManifestSha256': self.manifest_pin,
                        'releaseId': read_json(self.journal / 'draft.result.json')['releaseId']}
            if self.browser:
                require(registry_check is not None, 'Missing npm publication gate')
            self._check_intent('publish', expected)
            release = self.client.get_release(expected['releaseId'])
            if release.get('draft') is False:
                require((self.journal / 'publish.intent.json').exists(),
                        'Release was published outside this journal; explicit reconciliation required')
                receipt = self._verify(False)
                if self.browser:
                    registry_check(receipt)
            else:
                draft = self._verify(True)
                if self.browser:
                    registry_check(draft)
                self._intent('publish', expected)
                self.client.publish_release(expected['releaseId'])
                receipt = self._verify(False)
            self._record('publish.result', receipt)
            return receipt

    def verify_published(self, *, body=None):
        with self._locked():
            return self._verify(False, body)

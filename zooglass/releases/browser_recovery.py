"""Offline npm and GitHub observations for the coordinated release rehearsal."""
from base64 import b64encode
from hashlib import sha256, sha512
import json
import re

import browser_candidate
from coordination import PURPOSE, RehearsalCoordinator, _read, _version

REGISTRY = 'https://registry.npmjs.org/'
PACKAGE = '@zooglass/browser'
TAG = 'candidate'
NPM = {'npm-publish', 'npm-latest'}


def integrity(raw):
    return 'sha512-' + b64encode(sha512(raw).digest()).decode('ascii')


class BrowserRecovery(RehearsalCoordinator):
    """Only fixture backends. Revalidate both signed inputs on every advance."""

    stages = (
        'central-stage', 'staged-consumer', 'github-draft', 'central-publish',
        'central-public-verify', 'npm-publish', 'github-publish', 'service-public-verify',
        'browser-public-verify', 'docs-deploy', 'docs-verify',
        'website-latest', 'github-latest', 'npm-latest', 'closeout',
    )
    pointer_stages = RehearsalCoordinator.pointer_stages | {'npm-latest'}
    serialized_stages = pointer_stages | {'npm-publish'}

    def __init__(self, journal_root, package_pin, verify_package, backend, *,
                 directory, browser_pin, account, previous_tags):
        self.directory = directory
        self.browser_pin = browser_pin
        self.account = account
        self.previous_tags = dict(previous_tags)
        super().__init__(journal_root, package_pin, verify_package, backend, purpose=PURPOSE)

    def _package_identity(self, signed):
        identity = super()._package_identity(signed)
        version = identity['version']
        if (_version(version) < (0, 1, 5) or not re.fullmatch(r'[a-z0-9][a-z0-9._-]*', self.account)
                or any(not re.fullmatch(r'[a-z][a-z0-9._-]*', tag) or _version(v) >= _version(version)
                       for tag, v in self.previous_tags.items())):
            raise ValueError('Invalid npm account or stale release')
        value = browser_candidate.verify(self.directory, self.browser_pin)
        if (value['signedPackageSha256'] != self.pin or value['version'] != version
                or value['sourceCommit'] != identity['sourceCommit']
                or value['primaryFingerprint'] != signed['primaryFingerprint']
                or value['keySha256'] != signed['files']['embedded/evidence/public-key.asc']
                or value['combinedManifestSha256'] != signed['files']['combined-candidate.json']
                or value['serviceSha256'] != signed['files'][f'service/zooglass-{version}.jar']):
            raise ValueError('Browser transfer differs from the coordinated package')
        tarball, _ = browser_candidate.filenames(version)
        raw = self._archive(tarball, value['files'])
        return {**identity, 'browserManifestSha256': self.browser_pin, 'archives': value['files'],
                'npm': {'registry': REGISTRY, 'name': PACKAGE, 'account': self.account,
                        'tag': TAG, 'integrity': integrity(raw), 'previousTags': dict(self.previous_tags)}}

    def _archive(self, name, files):
        raw = (self.directory / 'downloads' / name).read_bytes()
        if files[name] != {'sha256': sha256(raw).hexdigest(), 'bytes': len(raw)}:
            raise ValueError('Browser archive changed')
        return raw

    def _registry(self):
        version = self.identity['version']
        state = self.backend.registry(PACKAGE, version)
        for key, expected in {'registry': REGISTRY, 'account': self.account, 'role': 'owner',
                              'name': PACKAGE, 'version': version}.items():
            if state.get(key) != expected:
                raise ValueError('Unexpected npm registry, package or owner')
        tags = self.identity['npm']['previousTags']
        if state['tarball'] is None:
            if state['integrity'] is None and state['tags'] == tags:
                return 'absent'
            raise ValueError('Unexpected npm metadata before publication')
        expected = self.identity['npm']['integrity']
        if state['integrity'] != expected or integrity(state['tarball']) != expected:
            raise ValueError('Registry integrity or downloaded tarball differs')
        self._require_intent('npm-publish')
        published = {**tags, TAG: version}
        if state['tags'] == published:
            return 'published'
        if state['tags'] == {**published, 'latest': version}:
            self._require_intent('npm-latest')
            return 'promoted'
        raise ValueError('Unexpected distribution tags')

    def _require_intent(self, operation):
        path = self.journal / (operation + '.intent.json')
        previous = _read(self.journal / 'previous-pointers.json') if operation == 'npm-latest' else None
        if not path.exists() or _read(path) != self._intent(operation, previous):
            raise ValueError('Unexpected npm change without a matching intent')

    def _step(self, stage):
        self._registry()
        return super()._step(stage)

    def _inspect(self, stage):
        if stage not in NPM:
            observation = super()._inspect(stage)
            if stage in {'github-draft', 'github-publish'} and observation.get('state') == 'matching':
                self._verify_downloads(stage)
            return observation
        state = self._registry()
        if state == 'absent' or (stage == 'npm-latest' and state != 'promoted'):
            return {'state': 'absent'}
        evidence = json.dumps([stage, self.identity], sort_keys=True).encode()
        return {'state': 'matching', 'purpose': PURPOSE, 'stage': stage, 'identity': self.identity,
                'operationId': stage + '-' + self.identity['version'], 'evidenceSha256': sha256(evidence).hexdigest()}

    def _verify_downloads(self, stage):
        for name, pin in self.identity['archives'].items():
            raw = self.backend.download(stage, name)
            if len(raw) != pin['bytes'] or sha256(raw).hexdigest() != pin['sha256']:
                raise ValueError('GitHub browser download differs')

    def _execute(self, stage, intent):
        if stage not in NPM:
            return super()._execute(stage, intent)
        version = self.identity['version']
        if stage == 'npm-publish':
            name, _ = browser_candidate.filenames(version)
            raw = self._archive(name, self.identity['archives'])
            if self._registry() != 'absent':
                raise ValueError('Registry changed before publication')
            self.backend.publish(PACKAGE, version, TAG, raw)
        else:
            if self._registry() != 'published':
                raise ValueError('Registry changed before promotion')
            self.backend.promote(PACKAGE, version)

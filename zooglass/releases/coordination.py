"""Offline rehearsal of coordinated publication recovery; no live transport or CLI.

The verifier supplies the signed package contract. The backend supplies synthetic
external observations, explicitly marked rehearsal-only. Neither these observations
nor a completed journal qualify a release or authorise publication. Future live
integration must use the existing embedded Publication and actual profile/manuals
qualification producers, rather than converting fixture evidence into approval.
"""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import re

STAGES = (
    'central-stage', 'staged-consumer', 'github-draft', 'central-publish',
    'central-public-verify', 'github-publish', 'service-public-verify',
    'docs-deploy', 'docs-verify', 'website-latest', 'github-latest', 'closeout',
)
POINTER_STAGES = {'website-latest', 'github-latest', 'closeout'}
PURPOSE = 'rehearsal-only'


def _hash(value):
    return isinstance(value, str) and re.fullmatch('[0-9a-f]{64}', value) is not None


def _version(value):
    if not isinstance(value, str) or not re.fullmatch(r'(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)', value):
        raise ValueError('Rehearsal promotion requires a stable numeric release version')
    return tuple(map(int, value.split('.')))


def _write(path, value):
    with path.open('x', encoding='utf-8') as output:
        json.dump(value, output, indent=2, sort_keys=True)
        output.write('\n')
        output.flush()
        os.fsync(output.fileno())
    _sync_directory(path.parent)


def _sync_directory(path):
    descriptor = os.open(path, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _durable_directory(path):
    # An intent is durable only if its directory and every new ancestor survive.
    # Sync existing ancestors too: a previous failed fsync may have left a newly
    # created directory visible but not durable. Never infer durability from exists().
    for directory in reversed((path, *path.parents)):
        directory.mkdir(exist_ok=True)
        _sync_directory(directory.parent)
    _sync_directory(path)


def _read(path):
    if path.is_symlink() or not path.is_file():
        raise ValueError('Missing or unsafe coordination record')
    value = json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(value, dict):
        raise ValueError('Invalid coordination record')
    return value


@contextmanager
def _lock(path):
    # Like the Central publisher, a crash leaves a lock requiring inspection.
    # Do not automatically break a lock whose owner might still be running.
    try:
        with path.open('x') as output:
            output.write('Inspect interrupted coordination before removing this lock.\n')
    except FileExistsError:
        raise ValueError('Coordination locked; inspect the previous operation') from None
    try:
        yield
    finally:
        path.unlink()


class RehearsalCoordinator:
    """Durable sequencing with an injected package verifier and fixture backend.

    verify_package(package_sha256) must revalidate the pinned signed package on every advance.
    backend.inspect(stage, identity) returns {state:'absent'|'conflict'} or
    {state:'matching', identity, stage, operationId, evidenceSha256, purpose}.
    backend.execute(stage, identity, intent) performs one fixture action;
    only a subsequent inspection can establish its outcome. backend.pointers()
    returns {'website': pointer, 'github': pointer}; pointer is null or an exact
    {'version', 'packageSha256'} pair. Every release uses the same journal_root.
    """

    stages = STAGES
    pointer_stages = POINTER_STAGES
    serialized_stages = POINTER_STAGES

    def __init__(self, journal_root, package_sha256, verify_package, backend, *, purpose):
        if purpose != PURPOSE or getattr(backend, 'purpose', None) != PURPOSE:
            raise ValueError('Only offline rehearsal backends are supported')
        if not _hash(package_sha256):
            raise ValueError('Invalid signed package manifest pin')
        self.verify_package = verify_package
        self.backend = backend
        self.pin = package_sha256
        self.root = Path(journal_root).resolve()
        self.identity = self._identity()
        self.journal = self.root / (self.identity['version'] + '-' + self.identity['sourceCommit'])

    def _identity(self):
        return self._package_identity(self.verify_package(self.pin))

    def _package_identity(self, value):
        version = value.get('version')
        _version(version)
        source = value.get('sourceCommit')
        if (not isinstance(source, str) or not re.fullmatch('[0-9a-f]{40}', source)
                or value.get('tag') != 'v' + version
                or value.get('status') != 'signed-local-qualified'
                or value.get('releaseReady') is not False
                or not isinstance(value.get('pending'), list) or not value['pending']):
            raise ValueError('Expected a verified, explicitly incomplete local package')
        return {'format': 1, 'purpose': PURPOSE, 'packageSha256': self.pin,
                'version': version, 'tag': value['tag'], 'sourceCommit': source}

    def _observation(self, stage, value):
        if value in ({'state': 'absent'}, {'state': 'conflict'}):
            return value
        if (not isinstance(value, dict)
                or set(value) != {'state', 'identity', 'stage', 'operationId', 'evidenceSha256', 'purpose'}
                or value['state'] != 'matching' or value['identity'] != self.identity
                or value['stage'] != stage or value['purpose'] != PURPOSE
                or not isinstance(value['operationId'], str) or not value['operationId']
                or len(value['operationId']) > 200 or not _hash(value['evidenceSha256'])):
            raise ValueError('Mismatched or incomplete rehearsal observation')
        return value

    def _pointers(self):
        value = self.backend.pointers()
        if not isinstance(value, dict) or set(value) != {'website', 'github'}:
            raise ValueError('Invalid latest pointers')
        for pointer in value.values():
            if pointer is not None:
                if not isinstance(pointer, dict) or set(pointer) != {'version', 'packageSha256'} or not _hash(pointer['packageSha256']):
                    raise ValueError('Invalid latest pointer identity')
                _version(pointer['version'])
        return value

    @property
    def target(self):
        return {'version': self.identity['version'], 'packageSha256': self.pin}

    def _promotion(self, stage, attempted):
        path = self.journal / 'previous-pointers.json'
        if not path.exists():
            if stage != 'website-latest' or attempted:
                raise ValueError('Missing previous promotion pointers')
            previous = self._pointers()
            for pointer in previous.values():
                if pointer is not None and _version(pointer['version']) >= _version(self.identity['version']):
                    raise ValueError('Refusing stale or conflicting latest promotion')
            _write(path, previous)
        previous = _read(path)
        current = self._pointers()
        expected = dict(previous)
        if stage != 'website-latest':
            expected['website'] = self.target
        if stage not in {'website-latest', 'github-latest'}:
            expected['github'] = self.target
        own = 'website' if stage == 'website-latest' else 'github'
        if attempted and stage in {'website-latest', 'github-latest'} and current.get(own) == self.target:
            expected[own] = self.target
        if current != expected:
            raise ValueError('Latest pointers changed; reconcile instead of moving them backwards')
        return previous

    def _verify_advanced(self, stage):
        current = self._pointers()
        owned = ('website',) if stage == 'website-latest' else ('website', 'github')
        if any(current[name] != self.target for name in owned):
            raise ValueError('Promotion observation does not match actual latest pointers')

    def _intent(self, stage, previous):
        intent = {**self.identity, 'stage': stage, 'previousPointers': previous}
        if stage in {'github-draft', 'github-publish', 'github-latest'}:
            intent['makeLatest'] = stage == 'github-latest'
        return intent

    def _inspect(self, stage):
        return self.backend.inspect(stage, self.identity)

    def _execute(self, stage, intent):
        self.backend.execute(stage, self.identity, intent)

    def _check_prerequisite(self, stage):
        previous = _read(self.journal / 'previous-pointers.json') if stage in self.pointer_stages else None
        if _read(self.journal / (stage + '.intent.json')) != self._intent(stage, previous):
            raise ValueError('Prerequisite intent differs from this release operation')
        result = self._observation(stage, _read(self.journal / (stage + '.result.json')))
        observed = self._observation(stage, self._inspect(stage))
        if result.get('state') != 'matching' or result != observed:
            raise ValueError('Prerequisite result differs from current external observation')

    def _step(self, stage):
        for prerequisite in self.stages[:self.stages.index(stage)]:
            self._check_prerequisite(prerequisite)
        intent_path = self.journal / (stage + '.intent.json')
        result_path = self.journal / (stage + '.result.json')
        attempted = intent_path.exists()
        previous = self._promotion(stage, attempted) if stage in self.pointer_stages else None
        intent = self._intent(stage, previous)
        if attempted and _read(intent_path) != intent:
            raise ValueError('Intent differs from this release operation')
        observed = self._observation(stage, self._inspect(stage))
        if result_path.exists():
            if not attempted or _read(result_path) != observed or observed['state'] != 'matching':
                raise ValueError('Recorded result differs from current external observation')
            if stage in self.pointer_stages:
                self._verify_advanced(stage)
            return observed
        if observed['state'] == 'conflict':
            raise ValueError('Conflicting external artifact or operation')
        if not attempted:
            _write(intent_path, intent)
        if observed['state'] == 'absent':
            if attempted:
                raise ValueError('Ambiguous prior attempt; inspect and reconcile, never blindly retry')
            self._execute(stage, intent)
            observed = self._observation(stage, self._inspect(stage))
            if observed['state'] != 'matching':
                raise ValueError('Operation outcome remains ambiguous; inspect before recovery')
        if stage in self.pointer_stages:
            self._promotion(stage, True)
            self._verify_advanced(stage)
        _write(result_path, observed)
        return observed

    def advance(self, stage):
        if stage not in self.stages:
            raise ValueError('Unknown coordinated release stage')
        if self._identity() != self.identity:
            raise ValueError('Signed package identity changed')
        _durable_directory(self.journal)
        with _lock(self.journal / '.lock'):
            path = self.journal / 'release.json'
            if path.exists():
                if _read(path) != self.identity:
                    raise ValueError('Journal belongs to a different package')
            else:
                if set(p.name for p in self.journal.iterdir()) != {'.lock'}:
                    raise ValueError('Cannot initialise nonempty coordination journal')
                _write(path, self.identity)
            if stage in self.serialized_stages:
                with _lock(self.root / '.promotion.lock'):
                    return self._step(stage)
            return self._step(stage)

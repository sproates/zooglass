"""Explicit editorial body revisions, separate from immutable signed release notes."""
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path

from admission import decode, fields, pinned, require
from compatibility_manifest import check_pin
from github_client import MAX_JSON, REPOSITORY, asset_name, commit_id, object_id, tag_name


@dataclass(frozen=True)
class PublishedBody:
    revision_pin: str
    release_id: int
    tag: str
    source_commit: str
    assets_pin: str
    notes_pin: str
    text: str

    def expected(self, release, manifest, assets_pin):
        require(release.get('id') == self.release_id and type(release.get('id')) is int
                and release.get('tag_name') == self.tag
                and self.tag == 'v' + manifest['version']
                and manifest['sourceCommit'] == self.source_commit
                and assets_pin == self.assets_pin
                and manifest['releaseNotesSha256'] == self.notes_pin,
                'Editorial revision belongs to another release or asset manifest')
        return self.text


@dataclass(frozen=True)
class PageRevision:
    path: Path
    pin: str
    previous: PublishedBody
    current: PublishedBody
    input_paths: tuple[Path, ...]

    def separate_outputs(self, *outputs):
        for output in outputs:
            output = Path(output).resolve()
            for source in self.input_paths:
                source = source.resolve()
                require(not output.is_relative_to(source) and not source.is_relative_to(output),
                        'Editorial revision inputs overlap output or journal')

    def recheck(self):
        require(load_revision(self.path, self.pin) == self, 'Editorial revision inputs changed')


def load_revision(path, pin):
    path = Path(path).absolute()
    value = decode(pinned(path, pin))
    fields(value, ('format', 'purpose', 'repository', 'releaseId', 'tag', 'sourceCommit',
                   'assetsManifestSha256', 'originalNotesSha256', 'previousBody', 'body'))
    require(type(value['format']) is int and value['format'] == 1
            and value['purpose'] == 'release-page-editorial-revision'
            and value['repository'] == REPOSITORY, 'Invalid editorial revision identity')
    object_id(value['releaseId']); tag_name(value['tag']); commit_id(value['sourceCommit'])
    check_pin(value['assetsManifestSha256']); check_pin(value['originalNotesSha256'])
    inputs, bodies = [path], []
    for key in ('previousBody', 'body'):
        ref = value[key]
        fields(ref, ('path', 'sha256'))
        # Body inputs are adjacent regular files, never arbitrary paths or URLs.
        asset_name(ref['path'])
        body_path = path.parent / ref['path']
        require(body_path != path and body_path not in inputs, 'Editorial inputs overlap')
        raw = pinned(body_path, ref['sha256'])
        require(len(raw) <= MAX_JSON, 'Editorial body exceeds GitHub client limit')
        text = raw.decode('utf-8')
        require(text.strip() and '\x00' not in text, 'Empty or invalid editorial body')
        inputs.append(body_path)
        bodies.append(PublishedBody(pin, value['releaseId'], value['tag'], value['sourceCommit'],
                                    value['assetsManifestSha256'], value['originalNotesSha256'], text))
    require(bodies[0].text != bodies[1].text, 'Editorial revision has no change')
    return PageRevision(path, pin, bodies[0], bodies[1], tuple(inputs))


def expected_body(release, notes, manifest, assets_pin, body=None):
    require(sha256(notes.encode('utf-8')).hexdigest() == manifest['releaseNotesSha256'],
            'Original signed release notes differ')
    return notes if body is None else body.expected(release, manifest, assets_pin)

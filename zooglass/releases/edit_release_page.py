"""Edit only a published GitHub release body using a separately pinned revision."""
import argparse
from hashlib import sha256
import json
from pathlib import Path

from admission import require
from github_client import GitHubClient, observe_after_write
from github_publication import GitHubPublication, durable_directory, read_json, verify_local, write_new
from public_service import public_identity
from release_page import load_revision


def latest_identity(client):
    value = client.get_latest()
    require(isinstance(value, dict) and type(value.get('id')) is int and value['id'] > 0
            and isinstance(value.get('tag_name'), str) and value.get('draft') is False
            and value.get('prerelease') is False, 'Invalid current GitHub Latest')
    return {'id': value['id'], 'tag': value['tag_name']}


def metadata(value, revision):
    require(isinstance(value, dict) and type(value.get('id')) is int
            and value['id'] == revision.current.release_id and value.get('tag_name') == revision.current.tag
            and value.get('name') == 'ZooGlass ' + revision.current.tag[1:]
            and value.get('draft') is False and value.get('prerelease') is False
            and isinstance(value.get('body'), str), 'Published release metadata differs')
    return {key: value.get(key) for key in ('id', 'tag_name', 'name', 'draft', 'prerelease', 'published_at')}


def edit(revision_path, revision_pin, assets, assets_pin, publication_journal, journal,
         *, approved_revision_pin, client=None):
    require(approved_revision_pin == revision_pin, 'Approval names another editorial revision')
    revision = load_revision(revision_path, revision_pin)
    assets, publication_journal, journal = map(lambda path: Path(path).resolve(),
                                              (assets, publication_journal, journal))
    for protected in (assets, publication_journal, *revision.input_paths):
        protected = protected.resolve()
        require(not journal.is_relative_to(protected) and not protected.is_relative_to(journal),
                'Editorial journal overlaps release inputs or publication journal')
    manifest = verify_local(assets, assets_pin)
    client = client or GitHubClient()
    publisher = GitHubPublication(assets, assets_pin, publication_journal, client=client)
    notes = (assets / 'release-notes.md').read_text()
    identity = {'format': 1, 'purpose': 'release-page-edit', 'revisionSha256': revision_pin,
                'releaseId': revision.current.release_id, 'tag': revision.current.tag,
                'sourceCommit': manifest['sourceCommit'], 'assetsManifestSha256': assets_pin,
                'originalNotesSha256': manifest['releaseNotesSha256'],
                'previousBodySha256': sha256(revision.previous.text.encode()).hexdigest(),
                'bodySha256': sha256(revision.current.text.encode()).hexdigest()}
    durable_directory(journal)

    # Hold the normal publisher lock while using its internal strict verifier.
    # This prevents this process from racing draft/asset/publish operations.
    with publisher._locked():
        intent_path, result_path = journal / 'intent.json', journal / 'result.json'
        existing = intent_path.exists() or intent_path.is_symlink()
        require(existing or not any(journal.iterdir()), 'Unexpected editorial journal contents')
        release = client.get_public_release(revision.current.tag)
        before_metadata = metadata(release, revision)
        current_latest = latest_identity(client)
        revision.current.expected(release, manifest, assets_pin)
        if existing:
            intent = read_json(intent_path)
            require(set(intent) == {'identity', 'metadata', 'latest', 'publication'}
                    and intent['identity'] == identity, 'Editorial journal belongs to another revision')
            require(before_metadata == intent['metadata'] and current_latest == intent['latest'],
                    'Release metadata or Latest changed during editorial update')
            require(release['body'] == revision.current.text,
                    'Ambiguous editorial mutation; inspect before resuming, never repeat the write')
        else:
            require(release['body'] == revision.previous.text, 'Current release body differs from reviewed predecessor')
            before = publisher._verify(False, revision.previous)
            public_identity(client, manifest, notes, assets_pin=assets_pin, body=revision.previous)
            final_before = client.get_public_release(revision.current.tag)
            require(metadata(final_before, revision) == before_metadata
                    and final_before['body'] == revision.previous.text
                    and latest_identity(client) == current_latest, 'Release metadata, body or Latest changed before edit')
            revision.recheck()
            require(verify_local(assets, assets_pin) == manifest, 'Local release assets changed')
            intent = {'identity': identity, 'metadata': before_metadata, 'latest': current_latest, 'publication': before}
            write_new(intent_path, intent)
            client.edit_release_body(revision.current.release_id, revision.current.tag, revision.current.text)

            def observe():
                value = client.get_public_release(revision.current.tag)
                require(metadata(value, revision) == before_metadata, 'Release metadata changed after edit')
                require(value['body'] in (revision.previous.text, revision.current.text),
                        'Conflicting release body after edit')
                return value['body']
            observe_after_write(observe, lambda body: body == revision.previous.text, 'Editorial release body')

        after = publisher._verify(False, revision.current)
        require(after == intent['publication'], 'Release assets or identity changed during editorial update')
        public_identity(client, manifest, notes, assets_pin=assets_pin, body=revision.current)
        final_after = client.get_public_release(revision.current.tag)
        require(metadata(final_after, revision) == intent['metadata']
                and final_after['body'] == revision.current.text
                and latest_identity(client) == intent['latest'], 'Release metadata, body or Latest changed after edit')
        revision.recheck()
        result = {'format': 1, 'status': 'edited', **identity, 'latest': intent['latest'],
                  'publication': after, 'metadata': intent['metadata']}
        if result_path.exists() or result_path.is_symlink():
            require(read_json(result_path) == result, 'Editorial result differs from retained observation')
        else:
            write_new(result_path, result)
        return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=['edit', 'verify'])
    for name in ('revision', 'assets', 'publication-journal'):
        parser.add_argument('--' + name, type=Path, required=True)
    for name in ('revision-sha256', 'assets-sha256'):
        parser.add_argument('--' + name, required=True)
    parser.add_argument('--journal', type=Path)
    parser.add_argument('--approved-revision-sha256')
    args = parser.parse_args()
    if args.command == 'edit':
        if args.journal is None or args.approved_revision_sha256 is None:
            parser.error('edit requires --journal and --approved-revision-sha256')
        result = edit(args.revision, args.revision_sha256, args.assets, args.assets_sha256,
                      args.publication_journal, args.journal, approved_revision_pin=args.approved_revision_sha256)
    else:
        require(args.journal is None and args.approved_revision_sha256 is None,
                'Verification does not accept edit controls')
        revision = load_revision(args.revision, args.revision_sha256)
        result = GitHubPublication(args.assets, args.assets_sha256,
                                   args.publication_journal).verify_published(body=revision.current)
        revision.recheck()
        result = {'status': 'verified', 'revisionSha256': revision.pin, 'publication': result}
    print(json.dumps(result, sort_keys=True))


if __name__ == '__main__':
    main()

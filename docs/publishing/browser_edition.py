"""Derive a browser edition from the verified candidate and retained browser inventory."""
import argparse
from pathlib import Path

import catalogue
from catalogue import decode, digest, read, require, MAX_JSON_BYTES
from export import check_plan
from handoff import encoded


def edition(candidate, browser, pin, previous_plan, guide_commit):
    """The signed inventory pin comes from release preparation, outside the transfer."""
    raw = read(browser / 'manifest.json', MAX_JSON_BYTES)
    require(digest(raw) == pin, 'Browser inventory differs from retained pin')
    inventory = decode(raw)
    combined = read(candidate / 'combined/manifest.json', MAX_JSON_BYTES)
    value = decode(combined)
    version = value['version']
    require(type(inventory['format']) is int and inventory['format'] == 1
            and inventory['purpose'] == 'browser-release-candidate' and inventory['releaseReady'] is False
            and inventory['tag'] == 'v' + version and catalogue.browser_names(version)
            and inventory['version'] == version and inventory['sourceCommit'] == value['source']['commit']
            and inventory['combinedManifestSha256'] == digest(combined)
            and inventory['serviceSha256'] == value['service']['sha256']
            and inventory['package'] == '@zooglass/browser'
            and set(inventory['files']) == catalogue.browser_names(version),
            'Browser inventory and candidate differ')
    artifacts = {name: {'path': 'first/payload/' + name, 'sha256': sha}
                 for name, sha in value['embeddedPayload'].items()}
    service = value['service']['file']
    artifacts[service] = {'path': 'combined/' + service, 'sha256': inventory['serviceSha256']}
    for name, item in inventory['files'].items():
        artifacts[name] = {'path': 'browser/downloads/' + name, 'sha256': item['sha256']}
    record = catalogue.check_record({
        'version': version, 'status': 'candidate', 'profiles': ['service', 'embedded'],
        'sourceCommit': inventory['sourceCommit'], 'tag': None, 'publishedAt': None,
        'coordinates': {'groupId': 'io.zooglass', 'artifactId': 'zooglass-embedded', 'version': version},
        'documentation': {'status': 'unprepared'}, 'artifacts': artifacts,
        'evidence': {
            'candidate.json': {'path': 'first/manifest.json', 'sha256': value['embeddedManifestSha256']},
            'combined.json': {'path': 'combined/manifest.json', 'sha256': digest(combined)},
        },
    })
    plan = decode(read(previous_plan, MAX_JSON_BYTES))
    plan.update(version=version, guideSourceCommit=guide_commit, documentationRevision=1,
                retrospective=guide_commit != record['sourceCommit'])
    topics = plan['topics']
    direct = next(t for t in topics if (t['profile'], t['id']) == ('service', 'browser'))
    direct['title'] = 'Connect directly over WebSocket'
    if not any(t['id'] == 'browser-client' and t['profile'] == 'service' for t in topics):
        topics.insert(topics.index(direct), {
            'id': 'browser-client', 'profile': 'service', 'title': 'Use the browser client',
            'source': 'zooglass/docs/service/browser-client.md'})
    check_plan(plan, record)
    return record, plan


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('candidate', 'browser', 'previous-plan', 'output'):
        parser.add_argument('--' + name, required=True, type=Path)
    parser.add_argument('--pin', required=True)
    parser.add_argument('--guide-commit', required=True)
    args = parser.parse_args()
    record, plan = edition(args.candidate, args.browser, args.pin, args.previous_plan, args.guide_commit)
    args.output.mkdir(parents=True, exist_ok=False)
    (args.output / 'plan.json').write_bytes(encoded(plan))
    (args.output / 'catalogue.json').write_bytes(encoded({'format': 1, 'latestComplete': None, 'editions': [record]}))

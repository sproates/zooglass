"""Explicit predecessor policy shared by preparation, qualification and package verification."""
import json

from candidate import common_version
from compatibility_manifest import digest, verify_baseline
from coordinates import GROUP, NAME, artifact_name
from published_baselines import COORDINATED, RECORDS, published_baseline

PREDECESSORS = {
    '0.1.4': (RECORDS, '0.1.3'),
    '0.1.5': (COORDINATED, '0.1.4'),
    '0.1.6': (COORDINATED, '0.1.5'),
}


def predecessor(version):
    if common_version(version) not in PREDECESSORS:
        raise ValueError('Classify the predecessor policy before qualifying another release version')
    directory, previous = PREDECESSORS[version]
    return directory / f'{previous}.json'


def required_record(version):
    path = predecessor(version)
    record = json.loads(path.read_text())
    if record['coordinates'] != f'{GROUP}:{NAME}:{path.stem}':
        raise ValueError('Expected the committed published predecessor coordinates')
    return record


def baseline_bindings(version, record):
    path = predecessor(version)
    return {'baseline': {'coordinates': {'groupId': GROUP, 'artifactId': NAME, 'version': path.stem},
                         'sourceCommit': record['sourceCommit']},
            'publishedRecordSha256': digest(path),
            'baselineManifestSha256': record['baselineManifestSha256']}


def require_baseline(directory, version):
    record = required_record(version)
    manifest, previous = verify_baseline(directory, record['baselineManifestSha256'])
    if not published_baseline(previous, record['baselineManifestSha256']):
        raise ValueError('A published predecessor is required, not a self-baseline')
    path = predecessor(version)
    if previous['coordinates']['version'] != path.stem or previous['source']['commit'] != record['sourceCommit']:
        raise ValueError('Baseline differs from the required published predecessor')
    if path.parent == COORDINATED and (
            manifest.get('candidateManifestSha256') != record['candidateManifestSha256']
            or previous['payload'][artifact_name(path.stem)] != record['librarySha256']):
        raise ValueError('Baseline differs from the coordinated release published bytes')
    return record

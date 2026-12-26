"""Recognise published evidence separately from version-specific API change policy."""
import json
from pathlib import Path

RECORDS = Path(__file__).with_name('releases')
COORDINATED = Path(__file__).with_name('coordinated-baselines')


def published_baseline(previous, baseline_sha256):
    matches = []
    for path in sorted([*RECORDS.glob('*.json'), *COORDINATED.glob('*.json')]):
        record = json.loads(path.read_text())
        if record.get('baselineManifestSha256') == baseline_sha256:
            matches.append(record)
    if not matches:
        return False
    if len(matches) != 1:
        raise ValueError('Published baseline pin is ambiguous')
    record = matches[0]
    coordinates = previous['coordinates']
    if (':'.join(coordinates[key] for key in ('groupId', 'artifactId', 'version')) != record['coordinates']
            or previous['source']['commit'] != record['sourceCommit']):
        raise ValueError('Published baseline identity differs from the release record')
    return True

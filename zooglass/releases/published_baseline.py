"""The published predecessor required by this coordinated release qualification."""
import json
from pathlib import Path

from candidate import common_version
from compatibility_manifest import verify_baseline
from published_baselines import published_baseline

RECORD = Path(__file__).resolve().parents[1] / 'embedded/releases/0.1.3.json'


def required_record(version):
    common_version(version)
    if version != "0.1.4":
        raise ValueError("Classify the predecessor policy before qualifying another release version")
    record = json.loads(RECORD.read_text())
    if record['coordinates'] != 'io.zooglass:zooglass-embedded:0.1.3':
        raise ValueError('Expected the committed published 0.1.3 baseline record')
    return record


def require_baseline(directory, version):
    record = required_record(version)
    _, previous = verify_baseline(directory, record['baselineManifestSha256'])
    if not published_baseline(previous, record['baselineManifestSha256']):
        raise ValueError('A published predecessor is required, not a self-baseline')
    if previous['coordinates']['version'] != '0.1.3' or previous['source']['commit'] != record['sourceCommit']:
        raise ValueError('Baseline differs from the required published predecessor')
    return record

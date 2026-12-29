"""Only the reviewed output additions against the pinned 0.1.5 public library."""
import json
from pathlib import Path

ROOT = Path(__file__).parent
RUNTIME = 'io.zooglass.embedded.EmbeddedRuntime'
OUTPUT_POLICY = 'classified 0.1.5-to-0.1.6 output addition; all prior declarations unchanged'


def classified_output(baseline, candidate, baseline_sha256, candidate_version):
    if candidate_version != '0.1.6':
        return False
    record = json.loads((ROOT / 'coordinated-baselines/0.1.5.json').read_text(encoding='utf-8'))
    if baseline_sha256 != record['baselineManifestSha256']:
        return False
    additions = json.loads((ROOT / 'output-api.json').read_text(encoding='utf-8'))
    methods = additions.pop(RUNTIME)
    old, new = baseline['classes'], candidate['classes']
    if RUNTIME not in old or set(old).intersection(additions):
        return False
    # The three new entry points form one block. Every prior member must remain in order.
    members = list(new.get(RUNTIME, []))
    if members.count(methods[0]) != 1:
        return False
    start = members.index(methods[0])
    if members[start:start + len(methods)] != methods:
        return False
    del members[start:start + len(methods)]
    return {**new, RUNTIME: members} == {**old, **additions}

"""The reviewed 0.1.2-to-0.1.3 API addition, not a general additive-change policy."""
import json
from pathlib import Path


RELEASE_RECORD = Path(__file__).with_name('releases') / '0.1.2.json'
RUNTIME = 'io.zooglass.embedded.EmbeddedRuntime'
RESULT = 'io.zooglass.embedded.ViewRegistrationResult'
METHOD = [
    'public io.zooglass.embedded.ViewRegistrationResult registerView(java.lang.String);',
    'descriptor: (Ljava/lang/String;)Lio/zooglass/embedded/ViewRegistrationResult;',
]
RESULT_API = [
    'public final class io.zooglass.embedded.ViewRegistrationResult extends java.lang.Enum<io.zooglass.embedded.ViewRegistrationResult> {',
    'public static final io.zooglass.embedded.ViewRegistrationResult REGISTERED;',
    'descriptor: Lio/zooglass/embedded/ViewRegistrationResult;',
    'public static final io.zooglass.embedded.ViewRegistrationResult UNCHANGED;',
    'descriptor: Lio/zooglass/embedded/ViewRegistrationResult;',
    'public static final io.zooglass.embedded.ViewRegistrationResult CONFLICT;',
    'descriptor: Lio/zooglass/embedded/ViewRegistrationResult;',
    'public static io.zooglass.embedded.ViewRegistrationResult[] values();',
    'descriptor: ()[Lio/zooglass/embedded/ViewRegistrationResult;',
    'public static io.zooglass.embedded.ViewRegistrationResult valueOf(java.lang.String);',
    'descriptor: (Ljava/lang/String;)Lio/zooglass/embedded/ViewRegistrationResult;',
]


def published_baseline(previous, baseline_sha256):
    """Called only after the baseline inventory and independently supplied pin verify."""
    record = json.loads(RELEASE_RECORD.read_text(encoding='utf-8'))
    if baseline_sha256 != record['baselineManifestSha256']:
        return False
    coordinates = previous['coordinates']
    if (':'.join(coordinates[key] for key in ('groupId', 'artifactId', 'version')) != record['coordinates']
            or previous['source']['commit'] != record['sourceCommit']):
        raise ValueError('Published baseline identity differs from the release record')
    return True


def classified_registration(baseline, candidate, baseline_sha256, candidate_version):
    record = json.loads(RELEASE_RECORD.read_text(encoding='utf-8'))
    if baseline_sha256 != record['baselineManifestSha256'] or candidate_version != '0.1.3':
        return False
    old, new = baseline['classes'], candidate['classes']
    if RESULT in old or set(new) != set(old) | {RESULT} or new.get(RESULT) != RESULT_API:
        return False
    members = list(new.get(RUNTIME, []))
    if members.count(METHOD[0]) != 1:
        return False
    position = members.index(METHOD[0])
    if members[position:position + 2] != METHOD:
        return False
    del members[position:position + 2]
    # Removing precisely the classified additions must leave every old declaration unchanged.
    remaining = {name: lines for name, lines in new.items() if name != RESULT}
    remaining[RUNTIME] = members
    return remaining == old

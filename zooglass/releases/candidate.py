"""Unsigned coordinated candidates, built from the existing embedded proof inputs."""
import argparse
import json
from pathlib import Path
import re
import shutil
import sys
import tempfile
from zipfile import ZipFile

EMBEDDED = Path(__file__).resolve().parents[1] / 'embedded'
sys.path.insert(0, str(EMBEDDED))
from coordinates import release_tag, validate_version
from release import compare_candidates, digest, verify_candidate


def common_version(value):
    version = validate_version(value, release=True)
    if tuple(map(int, version.split('.'))) < (0, 1, 4):
        raise ValueError('Combined releases start after embedded-only 0.1.3')
    return version


def properties(data, separator):
    # JAR manifests fold long attributes onto continuation lines.
    text = data.decode('utf-8').replace('\r\n', '\n').replace('\n ', '')
    result = {}
    for line in text.splitlines():
        if not line or line.startswith('#'):
            continue
        key, found, value = line.partition(separator)
        if not found or key in result:
            raise ValueError('Invalid or duplicate artifact metadata')
        result[key] = value.strip()
    return result


def verify_service(path, version, commit):
    """Check executable identity independently of the embedded subset proof."""
    if not re.fullmatch('[0-9a-f]{40}', commit):
        raise ValueError('Invalid source commit')
    with ZipFile(path) as jar:
        names = jar.namelist()
        if len(names) != len(set(names)):
            raise ValueError('Duplicate service archive entries')
        manifest = properties(jar.read('META-INF/MANIFEST.MF'), ':')
        expected = {'Main-Class': 'org.springframework.boot.loader.launch.JarLauncher',
                    'Start-Class': 'io.zooglass.ZooGlassApplication',
                    'Implementation-Version': version, 'ZooGlass-Source-Commit': commit}
        if any(manifest.get(key) != value for key, value in expected.items()):
            raise ValueError('Service executable version, entry point or source differs')
        pom = properties(jar.read('META-INF/maven/io.zooglass/zooglass/pom.properties'), '=')
        if pom != {'groupId': 'io.zooglass', 'artifactId': 'zooglass', 'version': version}:
            raise ValueError('Service Maven coordinates differ')
        required = {'org/springframework/boot/loader/launch/JarLauncher.class',
                    'BOOT-INF/classes/io/zooglass/ZooGlassApplication.class'}
        if not required.issubset(names):
            raise ValueError('Missing service executable classes')
        forbidden = ('io/zooglass/simulation/', 'io/zooglass/runtime/Timeline',
                     'io/zooglass/runtime/ControlledReceiptClock',
                     'io/zooglass/runtime/ControlledAlarmScheduler',
                     'io/zooglass/delivery/TimelineDelivery')
        for name in names:
            relative = name.removeprefix('BOOT-INF/classes/')
            if relative.startswith(forbidden):
                raise ValueError('Simulation code in service distribution')


def describe(first, second):
    left = verify_candidate(first)
    right = verify_candidate(second)
    report = compare_candidates(first, second)
    version = common_version(left['coordinates']['version'])
    commit = left['source']['commit']
    for directory in (first, second):
        verify_service(Path(directory) / 'inputs/service.jar', version, commit)
    # Embedded reproducibility intentionally ignores these complete service inputs.
    if left['inputs'] != right['inputs']:
        raise ValueError('Service/runtime clean-build bytes are not reproducible')
    return {'format': 1, 'version': version, 'tag': release_tag(version),
            'source': left['source'], 'tools': left['tools'],
            'embeddedManifestSha256': digest(Path(first) / 'manifest.json'),
            'secondEmbeddedManifestSha256': digest(Path(second) / 'manifest.json'),
            'service': {'file': f'zooglass-{version}.jar',
                        'sha256': left['inputs']['service.jar']},
            'runtimeSha256': left['inputs']['runtime.jar'],
            'embeddedPayload': report['payload'],
            'status': 'unsigned-unqualified'}


def assemble(first, second, output):
    first, second, output = Path(first).resolve(), Path(second).resolve(), Path(output).resolve()
    if output.exists():
        raise ValueError('Candidate destination already exists')
    for source in (first, second):
        if output.is_relative_to(source) or source.is_relative_to(output):
            raise ValueError('Combined output must be separate from embedded candidates')
    value = describe(first, second)
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent, prefix='combined-') as temporary:
        stage = Path(temporary) / 'candidate'
        stage.mkdir()
        shutil.copyfile(first / 'inputs/service.jar', stage / value['service']['file'])
        (stage / 'manifest.json').write_text(json.dumps(value, indent=2, sort_keys=True) + '\n')
        verify(stage, first, second)
        stage.rename(output)
    return value


def verify(directory, first, second):
    directory = Path(directory)
    expected = describe(Path(first), Path(second))
    if {p.name for p in directory.iterdir()} != {'manifest.json', expected['service']['file']}:
        raise ValueError('Unexpected combined candidate inventory')
    if any(p.is_symlink() or not p.is_file() for p in directory.iterdir()):
        raise ValueError('Combined candidate requires regular files')
    if json.loads((directory / 'manifest.json').read_text()) != expected:
        raise ValueError('Combined manifest differs from verified inputs')
    if digest(directory / expected['service']['file']) != expected['service']['sha256']:
        raise ValueError('Service distribution bytes changed')
    return expected


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--first', type=Path, required=True)
    parser.add_argument('--second', type=Path, required=True)
    parser.add_argument('--directory', type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(verify(args.directory, args.first, args.second), indent=2, sort_keys=True))


if __name__ == '__main__':
    main()

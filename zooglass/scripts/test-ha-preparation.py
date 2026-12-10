#!/usr/bin/env python3
"""Check HA preparation rejects stale source/class pairs; no Java or Docker is invoked."""
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch
import zipfile
sys.dont_write_bytecode = True
scripts = Path(__file__).resolve().parent
def load(name):
    spec = importlib.util.spec_from_file_location(name, scripts / (name + '.py'))
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result
with tempfile.TemporaryDirectory() as location:
    m = load('prepare-ha-controls')
    root = Path(location)
    m.SERVICE = root
    m.TARGET = root / 'target'
    m.TARGET.mkdir()
    m.OUTPUT = m.TARGET / 'ha-fence-controls'
    m.SOURCE = root / 'src/main/java' / m.PACKAGE / 'PostgresAuthority.java'
    m.SOURCE.parent.mkdir(parents=True)
    m.SOURCE.write_text(m.ORIGINAL)
    m.RUNTIME = m.TARGET / 'runtime.jar'
    m.SERVICE_JAR = m.TARGET / 'service.jar'
    for jar_path, prefix in ((m.RUNTIME, ''), (m.SERVICE_JAR, 'BOOT-INF/classes/')):
        with zipfile.ZipFile(jar_path, 'w') as jar:
            jar.writestr(prefix + m.AUTHORITY.as_posix(), b'authority')
    for name in m.ORACLE_SOURCES:
        source = root / 'src/test/java' / m.PACKAGE / (name + '.java')
        source.parent.mkdir(parents=True, exist_ok=True)
        source.write_text('source-' + name)
        cls = m.TARGET / 'test-classes' / m.PACKAGE / (name + '.class')
        cls.parent.mkdir(parents=True, exist_ok=True)
        cls.write_bytes(('class-' + name).encode())
    _, manifest = m.inputs()
    controls = {}
    for name, replacement in m.VARIANTS.items():
        cls = m.OUTPUT / name / m.AUTHORITY
        cls.parent.mkdir(parents=True)
        cls.write_bytes(name.encode())
        controls[name] = {'sourceSha256': m.digest(replacement.encode()), 'classSha256': m.file_hash(cls)}
    manifest['controls'] = controls
    (m.OUTPUT / 'manifest.json').write_text(json.dumps(manifest))
    m.verify()
    for name in ('PostgresTestDatabase', 'HaStaticProfileTests'):
        for base, suffix in ((root / 'src/test/java', '.java'), (m.TARGET / 'test-classes', '.class')):
            path = base / m.PACKAGE / (name + suffix)
            before = path.read_bytes()
            path.write_bytes(before + b'changed')
            try:
                m.verify()
                raise AssertionError('stale helper was accepted')
            except ValueError as error:
                assert 'Stale control preparation' in str(error)
            finally:
                path.write_bytes(before)
    calls = []
    def fake_javac(args, **kwargs):
        calls.append(args)
        destination = Path(args[args.index('-d') + 1]) / m.PACKAGE
        destination.mkdir(parents=True)
        for name in m.ORACLE_SOURCES:
            (destination / (name + '.class')).write_bytes(b'fresh-different-oracle')
    with patch.object(m.subprocess, 'run', side_effect=fake_javac):
        try:
            m.prepare('dependencies.jar')
            raise AssertionError('stale oracle was accepted during preparation')
        except ValueError as error:
            assert 'oracle/helper classes differ' in str(error)
    assert len(calls) == 1
    print('PASS: four changed helper source/class checks and stale oracle preparation rejection')
with tempfile.TemporaryDirectory() as location:
    m = load('prepare-ha-fault-agent')
    root = Path(location)
    m.SERVICE = root
    m.OUTPUT = root / 'output'
    m.SERVICE_JAR = root / 'service.jar'
    m.TARGETS = {'Example': ('io/example/Example', 'InstrumentWriter', m.digest(b'reviewed source'))}
    source = root / 'src/main/java/io/example/Example.java'
    source.parent.mkdir(parents=True)
    source.write_bytes(b'reviewed source')
    m.JAVA_SOURCES = ()
    with zipfile.ZipFile(m.SERVICE_JAR, 'w') as jar:
        jar.writestr('BOOT-INF/classes/io/example/Example.class', b'stale packaged class')
    def fake_javac(args, **kwargs):
        destination = Path(args[args.index('-d') + 1])
        if destination.name == 'reference':
            output = destination / 'io/example/Example.class'
            output.parent.mkdir(parents=True)
            output.write_bytes(b'current compiled source')
    with patch.object(m.subprocess, 'run', side_effect=fake_javac):
        try:
            m.prepare()
            raise AssertionError('stale packaged class was accepted')
        except ValueError as error:
            assert 'Packaged class differs from reviewed source' in str(error)
    print('PASS: stale packaged class rejected before transformation')
with tempfile.TemporaryDirectory() as location:
    root = Path(location)
    jar_path = root / 'candidate.jar'
    jar_path.write_bytes(b'candidate')
    pin = load('prepare-ha-fault-agent').file_hash(jar_path)
    for jar, sha, output in (
        (None, pin, root / 'agent'),
        (Path('relative.jar'), pin, root / 'agent'),
        (jar_path, None, root / 'agent'),
        (jar_path, pin + '\n', root / 'agent'),
        (jar_path, '0' * 64, root / 'agent'),
        (jar_path, pin, None),
        (jar_path, pin, Path('relative-agent')),
        (jar_path, pin, root),
    ):
        m = load('prepare-ha-fault-agent')
        with patch.object(m.subprocess, 'run', side_effect=AssertionError('Must not launch Java')):
            try:
                m.select_inputs(jar, sha, output)
                raise AssertionError('invalid candidate selection accepted')
            except ValueError:
                pass
    m = load('prepare-ha-fault-agent')
    m.select_inputs(jar_path, pin, root / 'agent')
    assert m.SERVICE_JAR == jar_path and m.AGENT == root / 'agent/ha-fault-agent.jar'
    jar_path.write_bytes(b'changed')
    try:
        m.inputs()
        raise AssertionError('changed candidate accepted')
    except ValueError as error:
        assert 'supplied SHA-256' in str(error)
    print('PASS: eight invalid selections and changed pinned candidate rejected without Java')

with tempfile.TemporaryDirectory() as location:
    m = load('prepare-ha-fault-agent')
    root = Path(location)
    m.SERVICE = root
    m.JAVA_SOURCES = ()
    source = root / 'src/main/java/io/example/Example.java'
    source.parent.mkdir(parents=True)
    source.write_bytes(b'reviewed source')
    m.TARGETS = {'Example': ('io/example/Example', 'InstrumentWriter', m.digest(source.read_bytes()))}
    candidate = root / 'candidate.jar'
    with zipfile.ZipFile(candidate, 'w') as jar:
        jar.writestr('BOOT-INF/classes/io/example/Example.class', b'original')
    m.select_inputs(candidate, m.file_hash(candidate), root / 'agent')
    m.OUTPUT.mkdir()
    _, manifest = m.inputs()
    manifest['targets']['Example']['instrumentedSha256'] = m.digest(b'instrumented')
    with zipfile.ZipFile(m.AGENT, 'w') as jar:
        jar.writestr('META-INF/MANIFEST.MF', m.ENTRY)
        jar.writestr(m.IDENTITY, m.properties(manifest))
        jar.writestr('barrier/Example.instrumented', b'instrumented')
        for name in ('WriterAgent.class', 'WriterBarrier.class'):
            jar.writestr(m.PACKAGE + name, b'fixture helper')
    manifest['agentSha256'] = m.file_hash(m.AGENT)
    m.MANIFEST.write_text(json.dumps(manifest))
    with patch.object(m.subprocess, 'run', side_effect=AssertionError('Verification must never compile')):
        m.verify()
        manifest['serviceSha256'] = '0' * 64
        m.MANIFEST.write_text(json.dumps(manifest))
        try:
            m.verify()
            raise AssertionError('snapshot agent accepted for candidate')
        except ValueError as error:
            assert 'Stale or changed fault agent' in str(error)
    print('PASS: candidate agent verifies without compilation; different-service manifest rejected')

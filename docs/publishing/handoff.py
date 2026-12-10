"""Prepare a resumable, immutable documentation-preview handoff; no network or publication."""
import argparse
from contextlib import contextmanager
import json
import os
from pathlib import Path
import shutil
import stat
from zipfile import ZipFile

import catalogue
import export as exporter
import prepare

EXPORT_FILES = {'content.zip', 'manifest.json', 'SHA256SUMS'}


def encoded(value):
    return (json.dumps(value, sort_keys=True, indent=2) + '\n').encode()


def directory(path):
    catalogue.require(stat.S_ISDIR(path.lstat().st_mode), 'Expected an ordinary directory')


def inventory(root, expected):
    directory(root)
    catalogue.require({p.name for p in root.iterdir()} == set(expected), 'Unexpected handoff inventory')


def sync(path):
    descriptor = os.open(path, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def write(path, value):
    with path.open('xb') as output:
        output.write(encoded(value))
        output.flush()
        os.fsync(output.fileno())
    sync(path.parent)


def input_path(base, value):
    catalogue.require(isinstance(value, str) and value and not Path(value).is_absolute(),
                      'Request paths must be relative to the request file')
    path = base / value
    catalogue.require(not path.is_symlink(), 'Symlink input is not allowed')
    return path.resolve()


def pinned(base, value):
    catalogue.keys(value, {'path', 'sha256'}, 'pinned input')
    catalogue.require(catalogue.sha(value['sha256']), 'Invalid input hash')
    path = input_path(base, value['path'])
    raw = catalogue.read(path, catalogue.MAX_JSON_BYTES)
    catalogue.require(catalogue.digest(raw) == value['sha256'], 'Pinned input hash mismatch')
    return catalogue.decode(raw), path


def request(path, repository):
    path = Path(path)
    value = catalogue.decode(catalogue.read(path, catalogue.MAX_JSON_BYTES))
    catalogue.keys(value, {'format', 'catalogue', 'editions'}, 'handoff request')
    catalogue.require(type(value['format']) is int and value['format'] == 1
                      and isinstance(value['editions'], list) and 1 <= len(value['editions']) <= 32,
                      'Invalid request format or edition count')
    records, catalogue_path = pinned(path.parent, value['catalogue'])
    catalogue.validate(records)
    editions, inputs, logical = [], [path.resolve(), catalogue_path], []
    for item in value['editions']:
        catalogue.keys(item, {'plan', 'prepared', 'sourceReferences'}, 'requested edition')
        plan, plan_path = pinned(path.parent, item['plan'])
        catalogue.require(isinstance(plan, dict), 'Invalid export plan')
        record = catalogue.edition(records, plan.get('version'))
        exporter.check_plan(plan, record)
        prepared = input_path(path.parent, item['prepared'])
        directory(prepared)
        prepare.verify(prepared, record)
        refs = item['sourceReferences']
        catalogue.require(isinstance(refs, list) and len(refs) <= 200
                          and all(isinstance(ref, str) for ref in refs) and len(set(refs)) == len(refs),
                          'Invalid source references')
        for ref in refs:
            exporter.git_file(repository, plan['guideSourceCommit'], exporter.safe_path(ref))
        refs = sorted(refs)
        editions.append((record, plan, prepared, refs))
        inputs.extend([plan_path, prepared])
        logical.append({'version': record['version'], 'planSha256': item['plan']['sha256'],
                        'sourceReferences': refs})
    catalogue.require(len({r['version'] for r, *_ in editions}) == len(editions), 'Duplicate requested edition')
    key = lambda value: tuple(map(int, value.split('.')))
    editions.sort(key=lambda item: key(item[0]['version']))
    logical.sort(key=lambda item: key(item['version']))
    identity = {'catalogueSha256': value['catalogue']['sha256'], 'editions': logical}
    return editions, inputs, {'format': 1, 'purpose': 'documentation-preview',
                             'catalogueSha256': value['catalogue']['sha256'],
                             'requestSha256': catalogue.digest(encoded(identity))}


def verified_export(path, record, plan, repository):
    inventory(path, EXPORT_FILES)
    raw = catalogue.read(path / 'content.zip')
    pin = catalogue.digest(raw)
    manifest = exporter.verify_bundle(path / 'content.zip', pin, record)
    catalogue.require(manifest['plan'] == plan, 'Export plan differs from request')
    catalogue.require(catalogue.read(path / 'manifest.json', catalogue.MAX_JSON_BYTES) == encoded(manifest)
                      and catalogue.read(path / 'SHA256SUMS', 100) == (pin + '  content.zip\n').encode(),
                      'Export sidecars differ from bundle')
    # Rehashed partial outputs are not authority: compare the actual pinned Git blobs.
    with ZipFile(path / 'content.zip') as archive:
        for source in exporter.check_plan(plan, record):
            catalogue.require(archive.read('content/' + source) == exporter.git_file(
                repository, plan['guideSourceCommit'], source), 'Export content differs from pinned source')
    return pin


def entry(record, plan, refs, pin):
    version = record['version']
    return {'version': version, 'bundle': f'editions/{version}/content.zip', 'sha256': pin,
            'sourceCommit': record['sourceCommit'], 'guideSourceCommit': plan['guideSourceCommit'],
            'documentationRevision': plan['documentationRevision'],
            'javadocSha256': record['artifacts'][f'zooglass-embedded-{version}-javadoc.jar']['sha256'],
            'sourceReferences': refs}


def verify(root, editions, identity, repository):
    inventory(root, {'handoff.json', 'editions'})
    inventory(root / 'editions', {record['version'] for record, *_ in editions})
    expected = dict(identity, editions=[entry(record, plan, refs, verified_export(
        root / 'editions' / record['version'], record, plan, repository))
        for record, plan, _, refs in editions])
    raw = catalogue.read(root / 'handoff.json', catalogue.MAX_JSON_BYTES)
    catalogue.require(raw == encoded(expected), 'Handoff differs from requested identity')
    return catalogue.digest(raw)


@contextmanager
def locked(path):
    # A process crash leaves a lock: inspect the previous operation before removing it.
    with path.open('x') as output:
        output.write('Inspect interrupted documentation handoff before removing this lock.\n')
    try:
        yield
    finally:
        path.unlink()


def produce(request_path, output, repository=exporter.ROOT):
    editions, inputs, identity = request(request_path, repository)
    output = Path(output).absolute()
    catalogue.require(not output.is_symlink(), 'Symlink output is not allowed')
    output = output.resolve()
    directory(output.parent)
    pending = output.with_name('.' + output.name + '.pending')
    lock = output.with_name('.' + output.name + '.lock')
    intent = pending.with_name(pending.name + '.intent.json')
    work = pending.with_name(pending.name + '.work')
    for target in (output, pending, lock, intent, work):
        catalogue.require(all(not target.is_relative_to(p) and not p.is_relative_to(target) for p in inputs),
                          'Output and state must be separate from inputs')
    with locked(lock):
        if output.exists():
            return verify(output, editions, identity, repository)
        if intent.exists() or intent.is_symlink():
            catalogue.require(catalogue.read(intent) == encoded(identity), 'Conflicting pending request')
        else:
            catalogue.require(not pending.exists() and not work.exists(), 'State without an intent requires inspection')
            write(intent, identity)
        if pending.exists() or pending.is_symlink():
            directory(pending)
            catalogue.require({p.name for p in pending.iterdir()} <= {'editions', 'handoff.json'},
                              'Unexpected partial handoff inventory')
        else:
            pending.mkdir(); sync(pending.parent)
        if not (pending / 'editions').exists():
            (pending / 'editions').mkdir(); sync(pending)
        directory(pending / 'editions')
        allowed = {record['version'] for record, *_ in editions}
        catalogue.require({p.name for p in (pending / 'editions').iterdir()} <= allowed, 'Unexpected partial edition')
        results = []
        for record, plan, prepared, refs in editions:
            destination = pending / 'editions' / record['version']
            if destination.exists() or destination.is_symlink():
                pin = verified_export(destination, record, plan, repository)
            else:
                # An interrupted export can leave only this bounded work directory.
                if work.exists() or work.is_symlink():
                    directory(work)
                    catalogue.require({p.name for p in work.iterdir()} <= EXPORT_FILES, 'Unexpected export work file')
                    for path in work.iterdir():
                        catalogue.read(path)
                    shutil.rmtree(work)
                exporter.export(record, plan, prepared, work, repository)
                pin = verified_export(work, record, plan, repository)
                for path in work.iterdir(): sync(path)
                sync(work)
                work.rename(destination); sync(destination.parent); sync(work.parent)
            results.append(entry(record, plan, refs, pin))
        manifest_path = pending / 'handoff.json'
        if not manifest_path.exists():
            write(manifest_path, dict(identity, editions=results))
        pin = verify(pending, editions, identity, repository)
        sync(pending / 'editions')
        sync(pending)
        pending.rename(output); sync(output.parent)
        return pin



if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--request', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    print(produce(args.request, args.output))

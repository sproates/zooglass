#!/usr/bin/env python3
"""Explicitly import published baseline and compile compatibility consumer; never build service."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import tarfile
import tempfile
from urllib.request import Request, urlopen

from candidate import verify
from published_baseline import required_record, require_baseline
from prepare_compatibility import prepare_compatibility

LIMIT = 64_000_000


def baseline_archive(cache, record):
    asset = record['assets']['compatibility-baseline.tar.gz']
    cache = Path(cache)
    cache.mkdir(parents=True, exist_ok=True)
    path = cache / (asset['sha256'] + '.tar.gz')
    if path.is_symlink() or path.exists():
        if path.is_symlink() or sha256(path.read_bytes()).hexdigest() != asset['sha256']:
            raise ValueError('Cached published baseline archive hash differs')
        return path
    if 'url' not in asset:
        raise ValueError(f'Place the retained archive for {record["coordinates"]} at {path}')
    with urlopen(Request(asset['url'], headers={'User-Agent': 'ZooGlass-release-preparation/1'}), timeout=30) as response:
        data = response.read(LIMIT + 1)
    if len(data) > LIMIT or sha256(data).hexdigest() != asset['sha256']:
        raise ValueError('Downloaded published baseline archive hash/size differs')
    with tempfile.NamedTemporaryFile(dir=cache, delete=False) as temporary:
        staged = Path(temporary.name)
        temporary.write(data)
    try:
        staged.replace(path)
    finally:
        staged.unlink(missing_ok=True)
    return path


def extract_baseline(path, output):
    with tarfile.open(path, 'r:gz') as archive:
        members = archive.getmembers()
        if len(members) > 1000 or sum(m.size for m in members) > 128_000_000:
            raise ValueError('Baseline archive exceeds bounds')
        names = set()
        for member in members:
            name = member.name.rstrip('/')
            parts = name.split('/')
            if (not name or name.startswith('/') or '\\' in name or ':' in name
                    or any(p in ('', '.', '..') for p in parts) or parts[0] != 'baseline'
                    or not (member.isfile() or member.isdir()) or name.casefold() in names):
                raise ValueError('Unsafe baseline archive entry')
            names.add(name.casefold())
        archive.extractall(output, members=members, filter='data')
    return Path(output) / 'baseline'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--candidate', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--reference', type=Path, required=True)
    parser.add_argument('--baseline-cache', type=Path, required=True)
    args = parser.parse_args()
    root, output, reference, cache = (p.resolve() for p in
                                     (args.candidate, args.output, args.reference, args.baseline_cache))
    for left, right in ((output, root), (reference, root), (reference, output),
                        (cache, root), (cache, output), (reference, cache)):
        if left.is_relative_to(right) or right.is_relative_to(left):
            raise ValueError('Preparation, cache, reference and candidate must be separate')
    if output.exists() or reference.exists():
        raise ValueError('Use new preparation and reference destinations')
    value = verify(root / 'combined', root / 'first', root / 'second')
    record = required_record(value['version'])
    archive = baseline_archive(cache, record)
    with tempfile.TemporaryDirectory() as temporary:
        baseline = extract_baseline(archive, temporary)
        require_baseline(baseline, value['version'])
        result = prepare_compatibility(root / 'first', output, baseline, record['baselineManifestSha256'])
    reference.parent.mkdir(parents=True, exist_ok=True)
    reference.write_text(json.dumps(result, indent=2, sort_keys=True) + '\n')
    print(f'Prepared compatibility against {record["coordinates"]}')


if __name__ == '__main__':
    main()

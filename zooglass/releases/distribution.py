"""Assemble and verify a deterministic unsigned service download; never build or sign."""
import argparse
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import tempfile
from zipfile import ZipFile, ZipInfo, ZIP_STORED

from candidate import verify as verify_candidate
from notices import checked_entries, inventory, json_bytes

ROOT = Path(__file__).resolve().parents[2]
GUIDE = Path(__file__).with_name('distribution-readme.md')
EXAMPLES = ROOT / 'zooglass/docs/examples/configuration'
EXAMPLE_FILES = ('orders-memory.json', 'sales-sqlite.json', 'run-example.mjs')


def archive_bytes(entries):
    buffer = BytesIO()
    with ZipFile(buffer, 'w', compression=ZIP_STORED) as archive:
        for name, data in sorted(entries.items()):
            info = ZipInfo(name, (1980, 1, 1, 0, 0, 0))
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            archive.writestr(info, data)
    with ZipFile(BytesIO(buffer.getvalue())) as archive:
        checked_entries(archive)
    return buffer.getvalue()


def payloads(combined, first, second):
    candidate = verify_candidate(combined, first, second)
    version = candidate['version']
    service_name = candidate['service']['file']
    service = Path(combined) / service_name
    texts, report = inventory(service)
    if report['unresolved']:
        raise ValueError('Missing upstream notice texts: ' + ', '.join(report['unresolved']))
    entries = {service_name: service.read_bytes(),
               'LICENSE': (ROOT / 'LICENSE').read_bytes(),
               'README.md': GUIDE.read_text().replace('{{version}}', version).encode(),
               'candidate.json': json_bytes(candidate), **texts}
    for name in EXAMPLE_FILES:
        entries['examples/' + name] = (EXAMPLES / name).read_bytes()
    prefix = f'zooglass-{version}/'
    archive_name = f'zooglass-{version}-service.zip'
    archive = archive_bytes({prefix + name: data for name, data in entries.items()})
    manifest = {'format': 1, 'version': version, 'source': candidate['source'],
                'combinedManifestSha256': sha256((Path(combined) / 'manifest.json').read_bytes()).hexdigest(),
                'status': 'unsigned-unqualified',
                'files': {service_name: sha256(entries[service_name]).hexdigest(),
                          archive_name: sha256(archive).hexdigest()},
                'archiveEntries': {prefix + name: sha256(data).hexdigest() for name, data in sorted(entries.items())}}
    manifest_name = f'zooglass-{version}-distribution.json'
    result = {service_name: entries[service_name], archive_name: archive,
              manifest_name: json_bytes(manifest)}
    result['SHA256SUMS'] = ''.join(f'{sha256(data).hexdigest()}  {name}\n'
                                  for name, data in sorted(result.items())).encode()
    return result


def verify(directory, combined, first, second):
    directory = Path(directory)
    expected = payloads(combined, first, second)
    if {p.name for p in directory.iterdir()} != set(expected):
        raise ValueError('Unexpected distribution inventory')
    for name, data in expected.items():
        path = directory / name
        if path.is_symlink() or not path.is_file() or path.read_bytes() != data:
            raise ValueError('Distribution differs from verified source inputs: ' + name)
    return {name: sha256(data).hexdigest() for name, data in expected.items()}


def assemble(output, combined, first, second):
    output = Path(output).resolve()
    if output.exists():
        raise ValueError('Distribution output already exists')
    for source in (combined, first, second):
        source = Path(source).resolve()
        if output.is_relative_to(source) or source.is_relative_to(output):
            raise ValueError('Distribution output must be separate from candidates')
    expected = payloads(combined, first, second)
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent, prefix='distribution-') as temporary:
        staged = Path(temporary) / 'distribution'
        staged.mkdir()
        for name, data in expected.items():
            (staged / name).write_bytes(data)
        staged.rename(output)
    return {name: sha256(data).hexdigest() for name, data in expected.items()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('operation', choices=('assemble', 'verify'))
    parser.add_argument('--candidate', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    function = assemble if args.operation == 'assemble' else verify
    print(json.dumps(function(args.output, args.candidate / 'combined', args.candidate / 'first',
                              args.candidate / 'second'), indent=2, sort_keys=True))


if __name__ == '__main__':
    main()

"""Prepare an unsigned npm package and static download from one fresh compilation."""
import argparse
import hashlib
import json
import re
import subprocess
import tarfile
import tempfile
from pathlib import Path
from zipfile import ZipFile, ZipInfo

CLIENT = Path(__file__).resolve().parents[1]
ROOT = CLIENT.parents[1]
TSC = ROOT / 'workbench/node_modules/typescript/bin/tsc'
MODULES = (
    'browser/zooglass-browser', 'browser/src/alarm', 'browser/src/attempt',
    'browser/src/options', 'browser/src/protocol', 'browser/src/store',
    'node/src/lossless',
)
NAME = '@zooglass/browser'


def compile_modules(directory):
    subprocess.run(['node', TSC, '-p', CLIENT / 'tsconfig.json', '--outDir', directory],
                   check=True, cwd=CLIENT)
    expected = {module + suffix for module in MODULES for suffix in ('.js', '.d.ts')}
    actual = {file.relative_to(directory).as_posix() for file in directory.rglob('*')
              if file.is_file()}
    if actual != expected:
        raise ValueError(f'Unexpected browser build inventory: {sorted(actual ^ expected)}')
    return {name: (directory / name).read_bytes() for name in expected}


def package_files(version, modules):
    source = json.loads((CLIENT / 'package.json').read_text())
    if source['name'] != NAME or source['private'] is not True:
        raise ValueError('Expected the private browser source package')
    metadata = {
        'name': NAME, 'version': version, 'type': 'module',
        'description': 'Live ZooGlass view subscriptions for browser applications',
        'license': 'MIT', 'exports': source['exports'],
        'repository': {'type': 'git', 'url': 'git+https://github.com/sproates/zooglass.git',
                       'directory': 'clients/browser'},
        'publishConfig': {'access': 'public'},
    }
    guide = Path(__file__).with_name('usage.md').read_text(encoding='utf-8')
    return {
        'package.json': (json.dumps(metadata, indent=2) + '\n').encode(),
        'README.md': guide.replace('VERSION', version).encode(),
        'LICENSE': (ROOT / 'LICENSE').read_bytes(),
        **{'dist/' + name: data for name, data in modules.items()},
    }


def pack(directory, destination, files):
    for name, data in files.items():
        path = directory / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        path.chmod(0o644)
    subprocess.run(['npm', 'pack', '--offline', '--ignore-scripts', '--silent',
                    '--pack-destination', destination.parent], cwd=directory, check=True)
    with tarfile.open(destination, 'r:gz') as archive:
        entries = archive.getmembers()
        if sorted(entry.name for entry in entries) != sorted('package/' + f for f in files):
            raise ValueError('Unexpected npm package inventory')
        for entry in entries:
            expected = files[entry.name.removeprefix('package/')]
            if not entry.isfile() or archive.extractfile(entry).read() != expected:
                raise ValueError(f'Unexpected npm entry: {entry.name}')


def download(destination, modules, files):
    contents = {
        'index.html': (CLIENT / 'example/index.html').read_bytes(),
        'LICENSE': files['LICENSE'], 'README.md': files['README.md'],
        **{name: data for name, data in modules.items() if name.endswith('.js')},
    }
    with ZipFile(destination, 'x') as archive:
        for name, data in sorted(contents.items()):
            entry = ZipInfo(name, (1980, 1, 1, 0, 0, 0))
            entry.create_system = 3
            entry.external_attr = 0o100644 << 16
            archive.writestr(entry, data)


def prepare(version, output):
    if not re.fullmatch(r'(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)', version):
        raise ValueError('Expected a stable numeric version')
    if output.exists() or output.is_symlink():
        raise FileExistsError(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as temp:
        root = Path(temp)
        modules = compile_modules(root / 'compiled')
        files = package_files(version, modules)
        result = root / 'result'
        result.mkdir()
        stem = f'zooglass-browser-{version}'
        pack(root / 'package', result / (stem + '.tgz'), files)
        download(result / (stem + '.zip'), modules, files)
        checksums = ''.join(f'{hashlib.sha256(p.read_bytes()).hexdigest()}  {p.name}\n'
                            for p in sorted(result.iterdir()))
        (result / 'SHA256SUMS').write_bytes(checksums.encode('ascii'))
        result.rename(output)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--version', required=True)
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    prepare(args.version, args.output.absolute())

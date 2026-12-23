"""Prepared inputs for release-byte browser and mixed adapter examples."""
import ast
import json
from pathlib import Path
import re
import shutil
import subprocess

from operational_inputs import ROOT, WORKBENCH, selected_java_identity
from compatibility_manifest import digest, inventory

BROKERS = {'kafka': 'adapters/kafka/test/broker.py',
           'rabbitmq': 'adapters/rabbitmq/test/broker_fixture.py'}
HARNESS_DIRECTORIES = ('workbench/src', 'workbench/test', 'zooglass/releases',
                       'clients/node/src', 'clients/node/dist', 'examples/mixed-orders',
                       'clients/browser/src', 'clients/browser/dist', 'demos/shared',
                       'demos/order-tracker/src', 'demos/order-tracker/dist',
                       'demos/order-tracker/pages', 'adapters/kafka/test',
                       'adapters/rabbitmq/test')


def images():
    result = {}
    for name, source in BROKERS.items():
        tree = ast.parse((ROOT / source).read_text())
        values = [node.value.value for node in tree.body if isinstance(node, ast.Assign)
                  and any(isinstance(target, ast.Name) and target.id == 'IMAGE' for target in node.targets)
                  and isinstance(node.value, ast.Constant)]
        if len(values) != 1 or not isinstance(values[0], str) or not re.fullmatch(r'[a-z0-9/._:-]+@sha256:[0-9a-f]{64}', values[0]):
            raise ValueError('Expected one pinned broker image')
        result[name] = values[0]
    return result


def require_images(values):
    for image in values.values():
        subprocess.run(['docker', 'image', 'inspect', image], check=True, timeout=15,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def adapters():
    result = {}
    for name in ('kafka', 'rabbitmq'):
        root = ROOT / 'adapters' / name
        pin = digest(root / 'target/prepared.json')
        subprocess.run(['python3', str(root / 'artifacts.py'), '--check'], check=True,
                       capture_output=True, timeout=30)
        if digest(root / 'target/prepared.json') != pin:
            raise ValueError('Adapter preparation changed during verification')
        result[name] = pin
    return result


def browser_identity():
    script = "import { chromium } from 'playwright'; console.log(JSON.stringify(chromium.executablePath()));"
    executable = Path(json.loads(subprocess.check_output(
        ['node', '--input-type=module', '-e', script], cwd=WORKBENCH, text=True, timeout=10)))
    if not executable.is_absolute() or not executable.is_file():
        raise ValueError('Prepare the pinned Chromium executable explicitly before qualification')
    pin = digest(executable)
    version = subprocess.check_output([str(executable), '--version'], text=True, timeout=15).strip()
    if not version or digest(executable) != pin:
        raise ValueError('Chromium executable changed during identity verification')
    return {'executable': str(executable), 'sha256': pin, 'version': version}


def path_tool_identity(name):
    executable = shutil.which(name)
    if not executable or not Path(executable).is_absolute():
        raise ValueError('Example tool must resolve to an absolute executable: ' + name)
    version = subprocess.check_output([executable, '--version'], text=True, timeout=10).strip()
    if not version:
        raise ValueError('Example tool returned no version: ' + name)
    return {'executable': str(Path(executable).resolve()), 'version': version}


def harness_files():
    files = {}
    for relative in HARNESS_DIRECTORIES:
        root = ROOT / relative
        if root.is_symlink() or not root.is_dir():
            raise ValueError('Missing prepared example input directory: ' + relative)
        for path in sorted(root.rglob('*')):
            if path.is_symlink():
                raise ValueError('Example harness inputs cannot contain symlinks')
            if path.is_file() and '__pycache__' not in path.parts:
                files[path.relative_to(ROOT).as_posix()] = digest(path)
    for relative in ('workbench/package.json', 'workbench/package-lock.json',
                     'clients/browser/zooglass-browser.ts', 'clients/browser/tsconfig.json',
                     'clients/browser/package.json', 'demos/order-tracker/tsconfig.json', 'clients/node/package.json',
                     'clients/node/package-lock.json', *BROKERS.values()):
        files[relative] = digest(ROOT / relative)
    packages = ['playwright', 'playwright-core', 'ws', 'tsx', 'esbuild']
    packages += ['@esbuild/' + path.name for path in (WORKBENCH / 'node_modules/@esbuild').iterdir() if path.is_dir()]
    for name in packages:
        directory = WORKBENCH / 'node_modules' / name
        if not directory.is_dir():
            raise ValueError('Missing prepared example dependency: ' + name)
        package_files = inventory(directory)
        if not package_files:
            raise ValueError('Empty prepared example dependency: ' + name)
        for relative, pin in package_files.items():
            files['dependencies/' + name + '/' + relative] = pin
    return files


def harness_identity():
    return {'files': harness_files(), 'adapters': adapters(), 'images': images(),
            'browser': browser_identity(), 'java': selected_java_identity(),
            'adapterJava': path_tool_identity('java'),
            'fixturePython': path_tool_identity('python3'),
            'node': subprocess.check_output(['node', '--version'], text=True, timeout=10).strip()}

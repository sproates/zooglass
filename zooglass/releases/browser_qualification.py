"""Exercise the signed rehearsal downloads against two prepared JARs, without builds."""
import argparse
import os
from pathlib import Path
import shutil
import tempfile
from zipfile import ZipFile

from browser_candidate import ROOT, filenames, payload, verify
from candidate import verify_service
from compatibility_manifest import digest, inventory, write_json
from example_qualification import verify_tap
from notices import checked_entries
from operational import command
from release import source_identity
from clients.browser.release.consumer import check_consumer

# First coordinated public service. Do not substitute the CI rehearsal of the same version.
PREVIOUS = {
    'version': '0.1.4',
    'sourceCommit': '269add5790936fb581f28a21723a5cbb4c82d2a3',
    'serviceSha256': 'c626cbef9c6e3f9ca87e56b8477113f3e2fb0e8d4edd53d0e7559e2fc9938f6b',
}
ENGINES = ('chromium', 'firefox', 'webkit')
CASES = {
    'browser-viewer': 'a plain page imports the browser client and follows the orders example',
    'browser-viewer-protected': 'protected viewer clears rendered and hidden data and requires new admission',
}


def require_jar(path, identity):
    if path.is_symlink() or digest(path) != identity['serviceSha256']:
        raise ValueError('Service differs from its pin')
    verify_service(path, identity['version'], identity['sourceCommit'])


def isolate(root, archive):
    # Only the extracted distribution can satisfy the browser fixture's module paths.
    for relative in ('workbench/src', 'workbench/test/browser', 'zooglass/docs/examples/configuration'):
        shutil.copytree(ROOT / relative, root / relative)
    workbench = root / 'workbench'
    for file in ('package.json', 'tsconfig.json'):
        shutil.copyfile(ROOT / 'workbench' / file, workbench / file)
    (workbench / 'node_modules').symlink_to(ROOT / 'workbench/node_modules', target_is_directory=True)
    with ZipFile(archive) as web:
        checked_entries(web)
        web.extractall(root / 'clients/browser/dist')
    return workbench


def run_checks(downloads, version, services, evidence):
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        npm, web = filenames(version)
        check_consumer(root / 'consumer', downloads / npm, version)
        workbench = isolate(root, downloads / web)
        jar = root / 'zooglass/target/zooglass.jar'
        jar.parent.mkdir()
        assets = root / 'clients/browser/dist'
        expected = inventory(assets)
        for label, (original, identity) in services.items():
            require_jar(original, identity)
            shutil.copyfile(original, jar)
            require_jar(jar, identity)
            for case, title in CASES.items():
                log = evidence / f'{label}-{case}.tap'
                command(['node', '--import', 'tsx', '--test', '--test-reporter=tap',
                         f'test/browser/{case}.test.ts'], log, dict(os.environ), 300, cwd=workbench)
                verify_tap(log, [f'{engine}: {title}' for engine in ENGINES])
            require_jar(jar, identity)
            require_jar(original, identity)
            if inventory(assets) != expected:
                raise ValueError('Extracted browser modules changed')


def qualify(directory, pin, previous, output):
    if output.exists():
        raise FileExistsError(output)
    value = verify(directory, pin)
    if source_identity()['commit'] != value['sourceCommit']:
        raise ValueError('Qualification requires the rehearsal checkout')
    require_jar(previous, PREVIOUS)
    services = {'candidate': (directory / 'service.jar', value), 'published': (previous, PREVIOUS)}
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as temp:
        staged = Path(temp) / 'results'
        staged.mkdir()
        frozen = Path(temp) / 'downloads'
        shutil.copytree(directory / 'downloads', frozen)
        if payload(frozen, value['version']) != value['files']:
            raise ValueError('Browser downloads changed before qualification')
        run_checks(frozen, value['version'], services, staged)
        if verify(directory, pin) != value or source_identity()['commit'] != value['sourceCommit']:
            raise ValueError('Browser candidate or source changed during qualification')
        write_json(staged / 'report.json', {
            'format': 1, 'purpose': value['purpose'], 'releaseReady': False,
            'browserManifestSha256': pin, 'signedPackageSha256': value['signedPackageSha256'],
            'version': value['version'], 'sourceCommit': value['sourceCommit'],
            'serviceSha256': value['serviceSha256'], 'previous': PREVIOUS,
            'engines': ENGINES, 'checks': list(CASES), 'logs': inventory(staged),
        })
        staged.rename(output)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('directory', 'previous', 'output'):
        parser.add_argument('--' + name, required=True, type=Path)
    parser.add_argument('--pin', required=True)
    qualify(**vars(parser.parse_args()))

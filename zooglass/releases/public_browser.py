"""Exercise an exact public npm install and the verified GitHub browser download."""
from base64 import b64encode
from hashlib import sha512
from io import BytesIO
import os
from pathlib import Path
import subprocess
import tarfile
import tempfile

from admission import decode, pinned, read, require, verification_environment
from browser_candidate import NAME, filenames
from browser_qualification import CASES, ENGINES, check_static, verify_tap
from clients.browser.release.consumer import check_exports
from coordinates import validate_version
from public_service_evidence import regular_inventory, verify_report as verify_service_report
from release_assets import encoded, pin

REGISTRY = 'https://registry.npmjs.org/'


def package_record(version, raw):
    validate_version(version, release=True)
    return {'version': version, 'resolved': f'{REGISTRY}{NAME}/-/browser-{version}.tgz',
            'integrity': 'sha512-' + b64encode(sha512(raw).digest()).decode('ascii')}


def verify_install(app, version, raw):
    lock = decode(read(app / 'package-lock.json'))
    packages = lock['packages']
    target = 'node_modules/' + NAME
    require(set(packages) == {'', target} and packages['']['dependencies'] == {NAME: version},
            'Unexpected browser dependency graph')
    expected = package_record(version, raw)
    require(all(packages[target].get(k) == v for k, v in expected.items()),
            'Public npm resolution differs from release archive')
    with tarfile.open(fileobj=BytesIO(raw), mode='r:gz') as archive:
        files = {}
        for entry in archive:
            require(entry.isfile() and entry.name.startswith('package/') and entry.name not in files,
                    'Unexpected browser tarball entry')
            files[entry.name] = pin(archive.extractfile(entry).read())
    installed = regular_inventory(app / 'node_modules')
    installed.pop('.package-lock.json', None)
    require(installed == {NAME + '/' + k.removeprefix('package/'): v for k, v in files.items()},
            'Installed browser files differ from release archive')


def install(version, raw):
    validate_version(version, release=True)
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        app = root / 'app'
        app.mkdir()
        (app / 'package.json').write_text('{"private":true,"type":"module"}')
        env = {'PATH': os.environ['PATH'], 'HOME': temp}
        subprocess.run(['npm', 'install', f'{NAME}@{version}', '--save-exact', '--ignore-scripts',
                        '--no-audit', '--no-fund', '--no-update-notifier', '--fetch-retries=0', '--cache', root / 'cache',
                        '--userconfig', root / 'user.conf', '--globalconfig', root / 'global.conf',
                        '--registry=' + REGISTRY], cwd=app, env=env, check=True, timeout=120,
                       stdin=subprocess.DEVNULL)
        verify_install(app, version, raw)
        check_exports(app, version, env=env)
        verify_install(app, version, raw)


def inputs(admitted, handoff, assets, assets_pin, service, service_pin):
    require(admitted.summary['format'] == 2, 'Expected a browser release')
    report = verify_service_report(admitted, handoff, assets, assets_pin, service, service_pin)
    version = report['version']
    browser = admitted.summary['browser']
    npm, web = filenames(version)
    downloads = service / 'downloads'
    raw = pinned(downloads / npm, browser['files'][npm]['sha256'])
    static = pinned(downloads / web, browser['files'][web]['sha256'])
    jar = downloads / f'zooglass-{version}.jar'
    identity = {'version': version, 'sourceCommit': report['sourceCommit'],
                'serviceSha256': report['files']['downloads/' + jar.name]}
    expected = {**identity, 'format': 1, 'scope': 'public-browser-consumer', 'releaseReady': False,
                'releaseId': report['releaseId'], 'publicServiceReportSha256': service_pin,
                'assetsManifestSha256': assets_pin, 'browserManifestSha256': browser['manifestSha256'],
                'package': NAME, 'npm': package_record(version, raw), 'downloads': browser['files'],
                'engines': list(ENGINES), 'checks': list(CASES), 'status': 'passed'}
    return expected, raw, BytesIO(static), (jar, identity)


def report_with_logs(output, expected):
    files = regular_inventory(output)
    files.pop('report.json', None)
    require(set(files) == {f'public-{case}.tap' for case in CASES}, 'Incomplete public browser logs')
    for case, title in CASES.items():
        verify_tap(output / f'public-{case}.tap', [f'{engine}: {title}' for engine in ENGINES])
    return {**expected, 'logs': files}


def qualify(admitted, handoff, assets, assets_pin, service, service_pin, output):
    output = Path(output).absolute()
    for source in (*admitted.input_paths, handoff, assets, service):
        require(not output.resolve().is_relative_to(source.resolve())
                and not source.resolve().is_relative_to(output.resolve()), 'Browser evidence overlaps inputs')
    require(not output.exists() and not output.is_symlink(), 'Browser evidence already exists')
    args = admitted, handoff, assets, assets_pin, service, service_pin
    expected, raw, web, jar = inputs(*args)
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as temp:
        staged = Path(temp) / 'evidence'
        staged.mkdir()
        install(expected['version'], raw)
        environment = verification_environment()
        environment.pop('ZOOGLASS_HA_FAULT_AGENT_DIRECTORY', None)
        check_static(web, {'public': jar}, staged, environment)
        require(inputs(*args)[0] == expected, 'Public browser inputs changed')
        data = encoded(report_with_logs(staged, expected))
        (staged / 'report.json').write_bytes(data)
        staged.rename(output)
    return pin(data)


def verify_report(admitted, handoff, assets, assets_pin, service, service_pin, output, report_pin):
    expected = inputs(admitted, handoff, assets, assets_pin, service, service_pin)[0]
    report = report_with_logs(output, expected)
    require(pinned(output / 'report.json', report_pin) == encoded(report), 'Public browser evidence differs')
    return report

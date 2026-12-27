"""Install the selected archive in an empty project and check its public exports offline."""
import json
from pathlib import Path
import subprocess

TSC = Path(__file__).resolve().parents[3] / 'workbench/node_modules/typescript/bin/tsc'


def check_consumer(app, package, version):
    app.mkdir()
    (app / 'package.json').write_text('{"private":true,"type":"module"}')
    subprocess.run(['npm', 'install', '--offline', '--ignore-scripts', '--no-audit',
                    '--no-fund', '--cache', app / '.cache', package.resolve()],
                   cwd=app, check=True)
    check_exports(app, version)


def check_exports(app, version, *, env=None):
    installed = app / 'node_modules/@zooglass/browser'
    metadata = json.loads((installed / 'package.json').read_text())
    if (metadata['name'] != '@zooglass/browser' or metadata['version'] != version
            or metadata.get('private') or {'dependencies', 'scripts', 'devDependencies'} & metadata.keys()):
        raise ValueError('Unexpected installed browser package')
    (app / 'consumer.ts').write_text("""
import { createViewer, type Viewer } from '@zooglass/browser';
const makeViewer = (): Viewer => createViewer({
  access: 'open', resources: [{viewId: 'orders', entityId: '42'}],
});
const version = (v: Viewer): bigint | undefined =>
  v.getState().resources[0].current?.version;
// @ts-expect-error A protected screen needs a clearing hook.
createViewer({access: 'protected', resources: [], endpoint: 'wss://example.org'});
""")
    subprocess.run(['node', TSC, '--strict', '--target', 'es2023', '--module',
                    'nodenext', '--noEmit', 'consumer.ts'], cwd=app, check=True, env=env, timeout=90)
    subprocess.run(['node', '--input-type=module', '--eval', """
import { createViewer, Decimal, toSafeInteger } from '@zooglass/browser';
if (typeof createViewer !== 'function' || toSafeInteger(new Decimal('42')) !== 42) {
  throw new Error('Broken browser exports');
}
"""], cwd=app, check=True, env=env, timeout=90)

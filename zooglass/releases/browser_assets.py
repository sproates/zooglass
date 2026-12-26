"""Collect the admitted browser bytes for offline GitHub asset preparation."""
from hashlib import sha256

from admission import pinned, read, require
import browser_candidate


def collect(admitted, signed, public_key, limit):
    directory = admitted.browser_directory
    evidence = admitted.summary['browser']
    version = signed['version']
    require(directory is not None and directory in admitted.input_paths,
            'Browser transfer must be an admitted input')
    manifest = pinned(directory / 'manifest.json', evidence['manifestSha256'])
    signature = pinned(directory / 'manifest.json.asc', evidence['signatureSha256'])
    value = browser_candidate.verify(directory, evidence['manifestSha256'], purpose=browser_candidate.RELEASE)
    require(value['version'] == version and value['sourceCommit'] == signed['sourceCommit']
            and value['signedPackageSha256'] == admitted.package_sha256
            and value['primaryFingerprint'] == admitted.fingerprint
            and value['keySha256'] == sha256(public_key).hexdigest()
            and value['combinedManifestSha256'] == signed['files']['combined-candidate.json']
            and value['serviceSha256'] == signed['files'][f'service/zooglass-{version}.jar']
            and value['files'] == evidence['files'] and value['package'] == evidence['package'],
            'Browser inventory differs from admitted package')
    inventory = f'zooglass-browser-{version}-manifest.json'
    files = {inventory: manifest, inventory + '.asc': signature}
    tarball, static = browser_candidate.filenames(version)
    for name in (tarball, static):
        raw = read(directory / 'downloads' / name, limit)
        require(value['files'][name] == {'sha256': sha256(raw).hexdigest(), 'bytes': len(raw)},
                'Browser archive changed during preparation')
        files[name] = raw
    pinned(directory / 'manifest.json.asc', evidence['signatureSha256'])
    return {'package': value['package'], 'manifest': inventory, 'signature': inventory + '.asc',
            'tarball': tarball, 'static': static}, files

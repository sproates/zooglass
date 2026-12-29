"""Offline checks binding browser qualification to the signed release package."""
from hashlib import sha256
from pathlib import Path

from admission import decode, fields, pinned, read, require
from browser_candidate import RELEASE, verify
from compatibility_manifest import inventory
from example_qualification import verify_tap


# Pin the public service independently of same-version CI rehearsal bytes.
PREVIOUS_SERVICES = {
    '0.1.5': {
        'version': '0.1.4',
        'sourceCommit': '269add5790936fb581f28a21723a5cbb4c82d2a3',
        'serviceSha256': 'c626cbef9c6e3f9ca87e56b8477113f3e2fb0e8d4edd53d0e7559e2fc9938f6b',
    },
    '0.1.6': {
        'version': '0.1.5',
        'sourceCommit': 'd5ddb28b5f36595397abab177a6ec1128ec380dc',
        'serviceSha256': '1d2cdc444f91f7b6d6d364b252cf24a67af71c7d4464e662c40c4227061633b4',
    },
}
ENGINES = ('chromium', 'firefox', 'webkit')
CASES = {
    'browser-viewer': 'a plain page imports the browser client and follows the orders example',
    'browser-viewer-protected': 'protected viewer clears rendered and hidden data and requires new admission',
}


def previous_service(version):
    if version not in PREVIOUS_SERVICES:
        raise ValueError('Classify the published service before qualifying another browser version')
    return PREVIOUS_SERVICES[version].copy()


def verify_results(output, report_pin, value, manifest_pin):
    """Recheck the complete case inventory, including each engine's named TAP result."""
    output = Path(output)
    report = decode(pinned(output / 'report.json', report_pin))
    logs = inventory(output, {'report.json'})
    expected = {f'{service}-{case}.tap' for service in ('candidate', 'published') for case in CASES}
    require(set(logs) == expected, 'Incomplete or unexpected browser evidence')
    identity = {name: value[name] for name in
                ('purpose', 'version', 'sourceCommit', 'signedPackageSha256', 'serviceSha256')}
    require(isinstance(report, dict) and type(report.get('format')) is int and report.get('releaseReady') is False and
            report == {**identity, 'format': 1, 'releaseReady': False,
                       'browserManifestSha256': manifest_pin, 'previous': previous_service(value['version']),
                       'engines': list(ENGINES), 'checks': list(CASES), 'logs': logs},
            'Browser report differs from signed inputs or observed results')
    for service in ('candidate', 'published'):
        for case, title in CASES.items():
            verify_tap(output / f'{service}-{case}.tap',
                       [f'{engine}: {title}' for engine in ENGINES])
    require(inventory(output, {'report.json'}) == logs, 'Browser logs changed during verification')
    pinned(output / 'report.json', report_pin)


def admit(references, reference, bound, package_pin, fingerprint):
    fields(references, ('candidate', 'qualification'))
    directory, manifest_pin = reference(references['candidate'])
    output, report_pin = reference(references['qualification'])
    signature = directory / 'manifest.json.asc'
    signature_pin = sha256(read(signature)).hexdigest()
    value = verify(directory, manifest_pin, purpose=RELEASE)
    require(value['primaryFingerprint'] == fingerprint and value['signedPackageSha256'] == package_pin
            and all(value[k] == bound[k] for k in
                    ('version', 'sourceCommit', 'combinedManifestSha256', 'serviceSha256')),
            'Browser distribution belongs to another signer, package or service')
    verify_results(output, report_pin, value, manifest_pin)
    pinned(signature, signature_pin)
    return directory, {'manifestSha256': manifest_pin, 'signatureSha256': signature_pin,
                       'qualificationSha256': report_pin, 'package': value['package'], 'files': value['files']}

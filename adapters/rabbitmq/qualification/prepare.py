#!/usr/bin/env python3
"""Prepare pinned client libraries and compile only the standalone probe."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import urllib.request

LIBRARIES = {
    'com/rabbitmq/amqp-client/5.38.0/amqp-client-5.38.0.jar':
        '3ae93c541a6a79c200b0da3eaf3f5fb7da4ff0bc7fc4cab2623035d714f9bce8',
    'org/slf4j/slf4j-api/1.7.36/slf4j-api-1.7.36.jar':
        'd3ef575e3e4979678dc01bf1dcce51021493b4d11fb7f1be8ad982877c16a1c0',
}

def library_bytes(artifact, expected, seed):
    # An explicit seed is offline: missing/corrupt content must not silently
    # become a network request. Both sources use the same size and digest checks.
    stream = ((seed / artifact).open('rb') if seed is not None else
              urllib.request.urlopen('https://repo.maven.apache.org/maven2/' + artifact, timeout=30))
    with stream:
        content = stream.read(4 * 1024 * 1024 + 1)
    if len(content) > 4 * 1024 * 1024:
        raise ValueError('Unexpected library size: ' + artifact)
    if hashlib.sha256(content).hexdigest() != expected:
        raise ValueError('Unexpected library digest: ' + artifact)
    return content


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('destination', type=Path, help='absolute new directory')
    parser.add_argument('--seed', type=Path, help='absolute prepared Maven repository; disables downloads')
    args = parser.parse_args()
    if not args.destination.is_absolute() or (args.seed is not None and not args.seed.is_absolute()):
        parser.error('destination and seed must be absolute paths')
    root = args.destination
    root.mkdir()
    (root / 'lib').mkdir()
    (root / 'classes').mkdir()
    for artifact, expected in LIBRARIES.items():
        content = library_bytes(artifact, expected, args.seed)
        (root / 'lib' / Path(artifact).name).write_bytes(content)
    source = Path(__file__).with_name('ClientProbe.java')
    subprocess.run(['javac', '-cp', str(root / 'lib/*'), '-d', str(root / 'classes'),
                    str(source)], check=True, timeout=30)
    manifest = {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
                for p in sorted(root.rglob('*')) if p.is_file()}
    manifest['sourceSha256'] = hashlib.sha256(source.read_bytes()).hexdigest()
    (root / 'manifest.json').write_text(json.dumps(manifest, indent=2) + '\n')

if __name__ == '__main__':
    main()

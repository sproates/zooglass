#!/usr/bin/env python3
"""Explicitly download pinned client libraries and compile only the standalone probe."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import urllib.request

LIBRARIES = {
    'com/rabbitmq/amqp-client/5.38.0/amqp-client-5.38.0.jar':
        '3ae93c541a6a79c200b0da3eaf3f5fb7da4ff0bc7fc4cab2623035d714f9bce8',
    'org/slf4j/slf4j-api/1.7.36/slf4j-api-1.7.36.jar':
        'd3ef575e3e4979678dc01bf1dcce51021493b4d11fb7f1be8ad982877c16a1c0',
}

def main():
    if len(sys.argv) != 2 or not Path(sys.argv[1]).is_absolute():
        raise SystemExit('Usage: prepare.py ABSOLUTE_NEW_DIRECTORY')
    root = Path(sys.argv[1])
    root.mkdir()
    (root / 'lib').mkdir()
    (root / 'classes').mkdir()
    for artifact, expected in LIBRARIES.items():
        with urllib.request.urlopen('https://repo.maven.apache.org/maven2/' + artifact, timeout=30) as response:
            content = response.read(4 * 1024 * 1024 + 1)
        if hashlib.sha256(content).hexdigest() != expected:
            raise ValueError('Unexpected library digest: ' + artifact)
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

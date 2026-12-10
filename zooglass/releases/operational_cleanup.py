"""Remove this invocation's private HA files after verifying its containers are gone."""
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess


def docker(arguments, *, check=True, timeout=30):
    try:
        result = subprocess.run(['docker', *arguments], capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError):
        raise RuntimeError('Owned fixture cleanup Docker command did not complete') from None
    if check and result.returncode:
        raise RuntimeError('Owned fixture cleanup Docker command failed')
    return result


def ordinary_path(path, root):
    if root.is_symlink() or root.resolve() != root:
        raise ValueError('Unsafe owned temporary directory')
    for part in (path, *path.parents):
        if part == root:
            break
        if part.is_symlink():
            raise ValueError('Owned fixture cleanup refuses symlink paths')


def cleanup(private, parent, image):
    private, parent = Path(private), Path(parent).resolve()
    if (not private.is_absolute() or private.parent != parent
            or not private.name.startswith('zg-release-ha-') or private == parent):
        raise ValueError('Cleanup requires the owned release temporary directory')
    ordinary_path(private, private)
    fixture = private / 'handover/case-02-orderly-handover/fixture'
    data = fixture / 'database-data'
    ordinary_path(data, private)
    ownership = fixture / 'ownership.json'
    ordinary_path(ownership, private)
    if ownership.exists() or data.exists():
        owner = json.loads(ownership.read_text())
        run_id = owner.get('runId')
        if not isinstance(run_id, str) or not re.fullmatch('[0-9a-f]{12}', run_id):
            raise ValueError('Missing valid fixture ownership identity')
        # Recheck absence, including failed setup paths, before touching host files.
        for args in (['ps', '-a'], ['network', 'ls']):
            if docker([*args, '--filter', 'label=zooglass.ha-fixture=' + run_id,
                       '--format', '{{.Name}}' if args[0] == 'network' else '{{.Names}}']).stdout.strip():
                raise RuntimeError('Owned fixture resources remain; private files retained')
    if data.exists():
        if not data.is_dir():
            raise ValueError('Expected an owned PostgreSQL data directory')
        if not re.fullmatch(r'postgres:[a-zA-Z0-9_.-]+@sha256:[0-9a-f]{64}', image):
            raise ValueError('Cleanup requires the prepared pinned PostgreSQL image')
        name = 'zooglass-release-cleanup-' + secrets.token_hex(8)
        # Only directory ownership/permissions are required to unlink descendants.
        # find does not follow symlinks and stays on the one owned bind filesystem.
        script = 'find /owned -xdev -type d -exec chown "$1:$2" {} + -exec chmod u+rwx {} +'
        try:
            docker(['run', '--name', name, '--pull=never', '--network=none', '--read-only',
                    '--user', '0:0', '--cap-drop=ALL', '--cap-add=CHOWN', '--cap-add=FOWNER',
                    '--cap-add=DAC_OVERRIDE', '--security-opt=no-new-privileges',
                    '--mount', f'type=bind,source={data},target=/owned',
                    '--entrypoint', '/bin/sh', image, '-c', script, 'owned-cleanup',
                    str(os.getuid()), str(os.getgid())], timeout=60)
        finally:
            # A timed-out Docker client can leave its helper running. Remove by the
            # unique name owned here, then independently require its absence.
            docker(['rm', '--force', name], check=False)
            if docker(['ps', '-a', '--filter', 'name=^/' + name + '$', '--format', '{{.Names}}']).stdout.strip():
                raise RuntimeError('Owned cleanup helper remains; private files retained')
    shutil.rmtree(private)
    if private.exists():
        raise RuntimeError('Owned temporary files remain after cleanup')

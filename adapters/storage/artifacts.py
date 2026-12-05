"""Record reactor-built storage or verify the classes copied into an adapter."""
import json
from pathlib import Path
import sys
from adapter_artifacts import files_under, sha256, verify_jar

ROOT = Path(__file__).resolve().parent
MANIFEST = ROOT / 'target/prepared.json'
CLASSES = ROOT / 'target/classes'


def inventory():
    files = [ROOT / 'pom.xml', ROOT / 'artifacts.py', ROOT / 'adapter_artifacts.py']
    for base in (ROOT / 'src', CLASSES):
        files.extend(files_under(base))
    return {path.relative_to(ROOT).as_posix(): sha256(path)
            for path in sorted(files)}


def main():
    observed = inventory()
    if MANIFEST.is_symlink():
        raise ValueError('Unexpected symlink for storage preparation manifest')
    if sys.argv[1:] == ['--record']:
        MANIFEST.write_text(json.dumps(observed, indent=2) + '\n')
        return
    if len(sys.argv) != 3 or sys.argv[1] != '--check':
        raise ValueError('Use --record or --check COPIED_STORAGE_JAR')
    if not MANIFEST.is_file() or json.loads(MANIFEST.read_text()) != observed:
        raise ValueError('Storage preparation differs from the current sources or classes')
    verify_jar(CLASSES, Path(sys.argv[2]))


if __name__ == '__main__':
    main()

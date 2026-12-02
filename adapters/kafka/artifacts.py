#!/usr/bin/env python3
"""Record or verify explicitly prepared adapter artifacts. Verification never builds."""
import hashlib
import json
from pathlib import Path
import sys
import subprocess
import zipfile

ROOT = Path(__file__).resolve().parent
MANIFEST = ROOT / "target" / "prepared.json"
CLIENT = ROOT.parents[1] / "clients/java"


def inventory():
    files = [ROOT / "pom.xml", ROOT / "preparation/pom.xml", ROOT / "prepare.sh", ROOT / "artifacts.py"]
    for directory in ["src", "target/classes", "target/test-classes", "target/dependency"]:
        base = ROOT / directory
        if not base.is_dir() or base.is_symlink():
            raise ValueError(f"Missing prepared directory: {directory}; run prepare.sh")
        entries = list(base.rglob("*"))
        if any(p.is_symlink() for p in entries):
            raise ValueError("Symlinks are not prepared client evidence")
        files.extend(p for p in entries if p.is_file())
    result = {str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest()
              for p in sorted(files)}
    client_sources = [CLIENT / "pom.xml", *sorted((CLIENT / "src/main").rglob("*.java"))]
    for path in client_sources:
        if path.is_symlink():
            raise ValueError("Symlinked client source is not preparation evidence")
        result["client-source/" + str(path.relative_to(CLIENT))] = hashlib.sha256(path.read_bytes()).hexdigest()
    return result


def check_client():
    subprocess.run([sys.executable, str(CLIENT / "artifacts.py"), "--check"], check=True)
    classes = CLIENT / "target/classes"
    copied = ROOT / "target/dependency/zooglass-publication-client-0.1.0-SNAPSHOT.jar"
    with zipfile.ZipFile(copied) as jar:
        files = [p for p in classes.rglob("*") if p.is_file()]
        current_classes = {p.relative_to(classes).as_posix() for p in files if p.suffix == '.class'}
        if current_classes != {name for name in jar.namelist() if name.endswith('.class')}:
            raise ValueError("Copied client class inventory differs from current preparation")
        for path in files:
            if jar.read(path.relative_to(classes).as_posix()) != path.read_bytes():
                raise ValueError("Copied client differs from current preparation")



def main():
    check_client()
    observed = inventory()
    if sys.argv[1:] == ["--record"]:
        MANIFEST.write_text(json.dumps(observed, indent=2) + "\n")
    elif sys.argv[1:] == ["--check"]:
        if not MANIFEST.is_file() or json.loads(MANIFEST.read_text()) != observed:
            raise ValueError("Client preparation is missing or stale; run adapters/kafka/prepare.sh")
    else:
        raise ValueError("Use --record or --check")


if __name__ == "__main__":
    main()

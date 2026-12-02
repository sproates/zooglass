#!/usr/bin/env python3
"""Record or verify explicitly prepared adapter artifacts. Verification never builds."""
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent
MANIFEST = ROOT / "target" / "prepared.json"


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
    return {str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(files)}


def main():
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

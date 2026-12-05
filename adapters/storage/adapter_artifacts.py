"""Preparation evidence shared by the standalone Java input adapters."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import zipfile


def files_under(directory):
    if directory.is_symlink() or not directory.is_dir():
        raise ValueError(f"Missing prepared directory: {directory}")
    entries = list(directory.rglob("*"))
    if any(path.is_symlink() for path in entries):
        raise ValueError(f"Unexpected symlink under {directory}")
    return [path for path in entries if path.is_file()]


def sha256(path):
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"Expected a regular preparation input: {path}")
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verify_jar(classes, copied):
    if copied.is_symlink() or not copied.is_file():
        raise ValueError(f"Missing copied dependency: {copied}")
    files = files_under(classes)
    expected = sorted(path.relative_to(classes).as_posix() for path in files if path.suffix == ".class")
    with zipfile.ZipFile(copied) as jar:
        if not expected or sorted(name for name in jar.namelist() if name.endswith(".class")) != expected:
            raise ValueError(f"Copied class inventory differs: {copied.name}")
        for path in files:
            if jar.read(path.relative_to(classes).as_posix()) != path.read_bytes():
                raise ValueError(f"Copied dependency differs from prepared classes: {copied.name}")


def verify_adapter(root, args):
    if args not in (["--record"], ["--check"]):
        raise ValueError("Use --record or --check")
    client = root.parents[1] / "clients/java"
    storage = root.parent / "storage"
    dependencies = root / "target/dependency"
    subprocess.run([sys.executable, str(client / "artifacts.py"), "--check"], check=True)
    verify_jar(client / "target/classes", dependencies / "zooglass-publication-client-0.1.0-SNAPSHOT.jar")
    subprocess.run([sys.executable, str(storage / "artifacts.py"), "--check",
                    str(dependencies / "zooglass-adapter-storage-0.1.0-SNAPSHOT.jar")], check=True)

    files = [root / name for name in ["pom.xml", "preparation/pom.xml", "prepare.sh", "artifacts.py"]]
    for directory in ["src", "target/classes", "target/test-classes", "target/dependency"]:
        files.extend(files_under(root / directory))
    observed = {path.relative_to(root).as_posix(): sha256(path) for path in sorted(files)}
    for module, prefix in [(client, "client-source"), (storage, "storage-source")]:
        sources = [module / "pom.xml", module / "artifacts.py", *files_under(module / "src/main")]
        for path in sorted(sources):
            observed[f"{prefix}/{path.relative_to(module).as_posix()}"] = sha256(path)
    observed["storage-source/adapter_artifacts.py"] = sha256(Path(__file__))
    manifest = root / "target/prepared.json"
    if manifest.is_symlink():
        raise ValueError("Unexpected symlink for adapter preparation manifest")
    if args == ["--record"]:
        manifest.write_text(json.dumps(observed, indent=2) + "\n")
    elif not manifest.is_file() or json.loads(manifest.read_text()) != observed:
        raise ValueError(f"Adapter preparation is missing or stale; run adapters/{root.name}/prepare.sh")

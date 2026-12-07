"""Pinned, exhaustive evidence inventories; a manifest cannot authenticate itself."""
from hashlib import sha256
import json
from pathlib import Path
from zipfile import ZipFile

from coordinates import GROUP, NAME, artifact_name, validate_version
from artifact import EXTERNAL


def digest(path):
    return sha256(Path(path).read_bytes()).hexdigest()


def write_json(path, value):
    Path(path).write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def inventory(directory, excluded=()):
    root = Path(directory)
    result = {}
    for path in sorted(root.rglob("*")):
        if path.is_symlink():
            raise ValueError("Evidence must not contain symlinks")
        if path.is_file():
            name = path.relative_to(root).as_posix()
            if name not in excluded:
                result[name] = digest(path)
    return result


def check_pin(value):
    import re
    if not isinstance(value, str) or not re.fullmatch("[0-9a-f]{64}", value):
        raise ValueError("An independently retained baseline manifest SHA-256 is required")


def verify_baseline(directory, expected_sha256):
    directory = Path(directory)
    check_pin(expected_sha256)
    if digest(directory / "manifest.json") != expected_sha256:
        raise ValueError("Baseline manifest does not match the independently retained hash")
    manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
    if set(manifest) != {"format", "kind", "candidateManifestSha256", "files"} or manifest["format"] != 1 \
            or manifest["kind"] != "embedded-compatibility-baseline":
        raise ValueError("Unsupported compatibility baseline manifest")
    if manifest["files"] != inventory(directory, {"manifest.json"}):
        raise ValueError("Changed, missing or extra baseline evidence")
    candidate_path = directory / "candidate.json"
    if manifest["candidateManifestSha256"] != digest(candidate_path):
        raise ValueError("Baseline candidate identity differs")
    candidate = json.loads(candidate_path.read_text(encoding="utf-8"))
    coordinates = candidate.get("coordinates", {})
    version = validate_version(coordinates.get("version"), release=True)
    if coordinates != {"groupId": GROUP, "artifactId": NAME, "version": version}:
        raise ValueError("Unexpected baseline coordinates")
    required = {"candidate.json", "api.json", "consumer/CompatibilityProbe.java", "creation.json", "stores/state.sqlite"}
    files = set(manifest["files"])
    classes = {name for name in files if name.startswith("classes/")}
    if not classes or "classes/example/CompatibilityProbe.class" not in classes or any(
            not name.endswith(".class") or not name.startswith("classes/example/CompatibilityProbe") for name in classes):
        raise ValueError("Unexpected baseline consumer classes")
    jars = EXTERNAL | {artifact_name(version)}
    if files != required | classes | {"lib/" + name for name in jars}:
        raise ValueError("Unexpected baseline evidence inventory")
    if digest(directory / "lib" / artifact_name(version)) != candidate.get("payload", {}).get(artifact_name(version)):
        raise ValueError("Baseline library differs from recorded candidate")
    dependencies = {name: digest(directory / "lib" / name) for name in EXTERNAL}
    if candidate.get("dependencies") != dependencies:
        raise ValueError("Baseline dependencies differ from recorded candidate")
    creation = json.loads((directory / "creation.json").read_text(encoding="utf-8"))
    if creation != {"mode": "create", "assertionsPassed": True, "baselineVersion": 7, "finalVersion": 7}:
        raise ValueError("Baseline creation evidence is incomplete")
    with (directory / "stores/state.sqlite").open("rb") as database:
        if database.read(16) != b"SQLite format 3\x00":
            raise ValueError("Missing real SQLite baseline store")
    return manifest, candidate


def verify_preparation(directory, candidate_sha256, baseline_sha256, expected_sha256):
    directory = Path(directory)
    check_pin(expected_sha256)
    if digest(directory / "manifest.json") != expected_sha256:
        raise ValueError("Preparation manifest does not match the independently retained hash")
    value = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
    if set(value) != {"format", "baselineSha256", "candidateManifestSha256", "files", "compiler"} or value["format"] != 1:
        raise ValueError("Unsupported compatibility preparation")
    if value["baselineSha256"] != baseline_sha256 or value["candidateManifestSha256"] != candidate_sha256:
        raise ValueError("Stale candidate or baseline preparation")
    expected = inventory(directory / "recompiled")
    expected = {"recompiled/" + name: digest(directory / "recompiled" / name) for name in expected}
    expected["candidate-api.json"] = digest(directory / "candidate-api.json")
    if value["files"] != expected:
        raise ValueError("Changed recompiled consumer or API evidence")
    if not expected or "recompiled/example/CompatibilityProbe.class" not in expected:
        raise ValueError("Missing separately compiled consumer")
    if {path.name for path in directory.iterdir()} != {"baseline", "recompiled", "candidate-api.json", "manifest.json"}:
        raise ValueError("Unexpected prepared compatibility inventory")
    for name in expected:
        if name != "candidate-api.json" and (not name.startswith("recompiled/example/CompatibilityProbe") or not name.endswith(".class")):
            raise ValueError("Unexpected recompiled consumer inventory")
    return value

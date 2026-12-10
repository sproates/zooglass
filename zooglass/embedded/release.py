#!/usr/bin/env python3
"""Assemble and verify unsigned payloads. Never builds service/runtime artifacts or publishes."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
from zipfile import ZipFile
from archives import write_archive
from release_javadoc import PACKAGE_PAGE, package_source, verify_package
from publisher_environment import child_environment

import artifact
from artifact import ROOT, EXTERNAL, approved_entries, check_archive
from coordinates import GROUP, NAME, artifact_name, render_pom, validate_version

REPOSITORY = ROOT.parents[1]


def digest(path):
    return sha256(Path(path).read_bytes()).hexdigest()



def source_entries():
    source = ROOT.parent / "src/main/java"
    entries = {"META-INF/LICENSE": (REPOSITORY / "LICENSE").read_bytes()}
    for family in (ROOT / "classes.txt").read_text(encoding="utf-8").splitlines():
        name = "io/zooglass/" + family.replace(".", "/") + ".java"
        path = source / name
        if not path.is_file():
            raise ValueError("Missing allowed production source: " + name)
        entries[name] = path.read_bytes()
    package_doc = source / "io/zooglass/embedded/package-info.java"
    if package_doc.is_file():
        entries["io/zooglass/embedded/package-info.java"] = package_doc.read_bytes()
    return entries


def git(*args):
    return subprocess.check_output(["git", "-C", str(REPOSITORY), *args], text=True, env=child_environment()).strip()


def source_identity():
    if git("status", "--porcelain", "--untracked-files=all"):
        raise ValueError("Release preparation requires a clean committed checkout")
    return {"commit": git("rev-parse", "HEAD"), "tree": git("rev-parse", "HEAD^{tree}"),
            "files": {name: sha256(data).hexdigest() for name, data in sorted(source_entries().items())}}


def payload_names(version):
    validate_version(version, release=True)
    return {artifact_name(version), f"{NAME}-{version}.pom",
            artifact_name(version, "sources"), artifact_name(version, "javadoc")}


def read_provenance(path):
    value = json.loads(Path(path).read_text(encoding="utf-8"))
    if value.get("format") != 1 or value.get("preparation") != "clean-service-build":
        raise ValueError("Missing clean-build provenance")
    if value.get("source") != source_identity():
        raise ValueError("Stale source/build provenance")
    expected = {"service.jar": digest(artifact.SERVICE), "runtime.jar": digest(artifact.RUNTIME)}
    if value.get("inputs") != expected:
        raise ValueError("Stale input JAR provenance")
    return value


def javadoc_entries(proof, version):
    with tempfile.TemporaryDirectory() as temporary:
        destination = Path(temporary) / "api"
        source = ROOT.parent / "src/main/java/io/zooglass/embedded"
        staged = Path(temporary) / "source"
        staged.mkdir()
        for path in sorted(source.glob("*.java")):
            text = path.read_text(encoding="utf-8")
            if path.name == "package-info.java":
                text = package_source(text, version)
            (staged / path.name).write_text(text, encoding="utf-8")
        files = sorted(staged.glob("*.java"))
        subprocess.run(["javadoc", "-quiet", "-notimestamp", "-Xdoclint:all,-missing", "-Werror",
                        "-encoding", "UTF-8", "-charset", "UTF-8", "-docencoding", "UTF-8",
                        "-d", str(destination), "-classpath", str(proof / "lib" / "*"),
                        *map(str, files)], check=True)
        entries = {path.relative_to(destination).as_posix(): path.read_bytes()
                   for path in destination.rglob("*") if path.is_file()}
        if "index.html" not in entries or "io/zooglass/embedded/EmbeddedRuntime.html" not in entries:
            raise ValueError("Javadoc did not document the supported API")
        for data in entries.values():
            if str(REPOSITORY).encode() in data or temporary.encode() in data:
                raise ValueError("Javadoc contains an absolute build path")
        verify_package(entries[PACKAGE_PAGE], version)
        entries["META-INF/LICENSE"] = (REPOSITORY / "LICENSE").read_bytes()
        return entries


def assemble(proof, output, provenance_path, version):
    version = validate_version(version, release=True)
    provenance = read_provenance(provenance_path)
    proof, output = Path(proof), Path(output)
    from coordinates import prepared_version
    if prepared_version(proof) != version:
        raise ValueError("Prepared consumer version differs from candidate")
    artifact.check_preparation(proof)
    artifact.check_consumer(proof / "lib", proof / artifact_name(version))
    check_archive(proof / artifact_name(version), approved_entries())
    output.mkdir(parents=True, exist_ok=False)
    payload = output / "payload"
    payload.mkdir()
    inputs = output / "inputs"
    inputs.mkdir()
    shutil.copyfile(artifact.SERVICE, inputs / "service.jar")
    shutil.copyfile(artifact.RUNTIME, inputs / "runtime.jar")
    shutil.copyfile(proof / artifact_name(version), payload / artifact_name(version))
    (payload / f"{NAME}-{version}.pom").write_bytes(render_pom(version))
    write_archive(payload / artifact_name(version, "sources"), source_entries())
    write_archive(payload / artifact_name(version, "javadoc"), javadoc_entries(proof, version))
    shutil.copytree(proof, output / "proof")
    manifest = {"format": 1, "coordinates": {"groupId": GROUP, "artifactId": NAME, "version": version},
                "source": provenance["source"], "tools": provenance["tools"], "inputs": provenance["inputs"],
                "payload": {name: digest(payload / name) for name in sorted(payload_names(version))},
                "dependencies": {name: digest(proof / "lib" / name) for name in sorted(EXTERNAL)},
                "qualification": {"apiBaseline": "separate-report-required", "compatibility": "separate-report-required",
                                  "publication": "not-authorised", "releaseNotes": "pending-slice-3"}}
    (output / "manifest.json").write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    verify_candidate(output)
    return manifest


def verify_candidate(directory):
    """Validate fixed inventories and live source/provenance; hashes alone are not authority."""
    directory = Path(directory)
    if {p.name for p in directory.iterdir()} != {"payload", "inputs", "proof", "manifest.json"}:
        raise ValueError("Unexpected candidate directory inventory")
    value = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
    if value.get("format") != 1:
        raise ValueError("Unsupported candidate manifest")
    coordinate = value.get("coordinates", {})
    version = validate_version(coordinate.get("version"), release=True)
    if coordinate != {"groupId": GROUP, "artifactId": NAME, "version": version}:
        raise ValueError("Unexpected candidate coordinates")
    if value.get("source") != source_identity():
        raise ValueError("Stale candidate source provenance")
    names = payload_names(version)
    payload, inputs = directory / "payload", directory / "inputs"
    if {p.name for p in payload.iterdir()} != names or set(value.get("payload", {})) != names:
        raise ValueError("Unexpected unsigned payload inventory")
    if {p.name for p in inputs.iterdir()} != {"service.jar", "runtime.jar"}:
        raise ValueError("Unexpected input JAR inventory")
    if value.get("inputs") != {name: digest(inputs / name) for name in ["service.jar", "runtime.jar"]}:
        raise ValueError("Changed input JAR hash")
    if value["payload"] != {name: digest(payload / name) for name in names}:
        raise ValueError("Changed payload hash")
    check_archive(payload / artifact_name(version), approved_entries(inputs / "service.jar", inputs / "runtime.jar"))
    check_archive(payload / artifact_name(version, "sources"), source_entries())
    if (payload / f"{NAME}-{version}.pom").read_bytes() != render_pom(version):
        raise ValueError("Candidate POM differs from resolved version/metadata")
    with ZipFile(payload / artifact_name(version, "javadoc")) as docs:
        names = docs.namelist()
        if len(names) != len(set(names)) or "index.html" not in names or "io/zooglass/embedded/EmbeddedRuntime.html" not in names:
            raise ValueError("Invalid API Javadoc inventory")
        if PACKAGE_PAGE not in names:
            raise ValueError("Missing API package documentation")
        verify_package(docs.read(PACKAGE_PAGE), version)
        for name in names:
            if name.startswith("/") or ".." in Path(name).parts or "\\" in name:
                raise ValueError("Unsafe Javadoc path")
            if name.endswith(".java") or "io/zooglass/runtime/" in name:
                raise ValueError("Javadoc exposes unsupported implementation sources")
    proof = directory / "proof"
    from coordinates import prepared_version
    if prepared_version(proof) != version or (proof / "pom.xml").read_bytes() != render_pom(version):
        raise ValueError("Inconsistent prepared consumer coordinates")
    artifact.check_preparation(proof)
    if {p.name for p in (proof / "lib").iterdir()} != EXTERNAL | {artifact_name(version)}:
        raise ValueError("Unexpected candidate dependency inventory")
    if value.get("dependencies") != {name: digest(proof / "lib" / name) for name in EXTERNAL}:
        raise ValueError("Changed candidate dependency bytes")
    with ZipFile(inputs / "service.jar") as service:
        for name in EXTERNAL:
            if (proof / "lib" / name).read_bytes() != service.read("BOOT-INF/lib/" + name):
                raise ValueError("Dependency differs from build input")
    for path in [proof / artifact_name(version), proof / "lib" / artifact_name(version)]:
        if path.read_bytes() != (payload / artifact_name(version)).read_bytes():
            raise ValueError("Consumer library differs from candidate")
    return value


def compare_candidates(first, second):
    left, right = verify_candidate(first), verify_candidate(second)
    if left["coordinates"] != right["coordinates"] or left["source"] != right["source"] or left["tools"] != right["tools"]:
        raise ValueError("Rebuild provenance differs")
    if left["payload"] != right["payload"] or left["dependencies"] != right["dependencies"]:
        raise ValueError("Unsigned candidate is not reproducible")
    return {"source": left["source"]["commit"], "payload": left["payload"],
            "firstInputs": left["inputs"], "secondInputs": right["inputs"]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("candidate", type=Path)
    parser.add_argument("--compare", type=Path)
    args = parser.parse_args()
    result = compare_candidates(args.candidate, args.compare) if args.compare else verify_candidate(args.candidate)
    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()

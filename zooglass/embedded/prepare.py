#!/usr/bin/env python3
"""Explicit packaging and isolated Maven consumer preparation. Never builds the service."""
import argparse
from coordinates import DEFAULT_VERSION, GROUP, NAME, artifact_name, render_pom, validate_version
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
from archives import write_archive

from artifact import REGISTRATION_EXAMPLE, EXAMPLE, PROGRESS_EXAMPLE, FACT_EXAMPLE, OUTPUT, ROOT, approved_entries, check_consumer, probe_identity


def prepare_consumer(stage, repository, version):
    artifact = artifact_name(version)
    # Use only the consumer project, even when invoking the service's Maven wrapper.
    wrapper = ROOT.parent / ("mvnw.cmd" if os.name == "nt" else "mvnw")
    maven = [wrapper, "--batch-mode", f"-Dmaven.repo.local={repository}",
             f"-Dzooglass.embedded.version={version}", "-f", ROOT / "consumer/pom.xml"]
    subprocess.run([*maven, "org.apache.maven.plugins:maven-install-plugin:3.1.4:install-file",
                    f"-Dfile={stage / artifact}", f"-DpomFile={stage / 'pom.xml'}"],
                   cwd=ROOT.parent, check=True)
    libraries = stage / "lib"
    subprocess.run([*maven, "org.apache.maven.plugins:maven-dependency-plugin:3.9.0:copy-dependencies",
                    "-DincludeScope=runtime", f"-DoutputDirectory={libraries}"],
                   cwd=ROOT.parent, check=True)
    installed = {item.name for item in (repository / "io/zooglass").iterdir()}
    if installed != {"zooglass-embedded"}:
        raise ValueError(f"Unexpected project artifacts in isolated repository: {installed}")
    check_consumer(libraries, stage / artifact)
    subprocess.run(["javac", "--release", "25", "-proc:none", "-cp", str(libraries / "*"),
                    "-d", stage / "classes", ROOT / "consumer/PackagingProbe.java"], check=True)
    prepare_example(stage, repository, wrapper, EXAMPLE, "example-classes", version)
    prepare_example(stage, repository, wrapper, PROGRESS_EXAMPLE, "progress-classes", version)
    prepare_example(stage, repository, wrapper, FACT_EXAMPLE, "facts-classes", version)
    prepare_example(stage, repository, wrapper, REGISTRATION_EXAMPLE, "registration-classes", version)
    (stage / "probe.json").write_text(json.dumps(probe_identity(stage), indent=2), encoding="utf-8")


def prepare_example(stage, repository, wrapper, example, classes, version):
    """Resolve the application's own POM, without relying on the probe's dependency declaration."""
    artifact = artifact_name(version)
    libraries = stage / "example-lib"
    subprocess.run([wrapper, "--batch-mode", f"-Dmaven.repo.local={repository}",
                    f"-Dzooglass.embedded.version={version}", "-f", example / "pom.xml",
                    "org.apache.maven.plugins:maven-dependency-plugin:3.9.0:copy-dependencies",
                    "-DincludeScope=runtime", f"-DoutputDirectory={libraries}"],
                   cwd=ROOT.parent, check=True)
    check_consumer(libraries, stage / artifact)
    # All consumers resolve the same audited bytes. Keep one classpath for the walkthrough.
    shutil.rmtree(libraries)
    project = stage / "example-build"
    shutil.copytree(example / "src", project / "src")
    shutil.copyfile(example / "pom.xml", project / "pom.xml")
    subprocess.run([wrapper, "--batch-mode", f"-Dmaven.repo.local={repository}",
                    f"-Dzooglass.embedded.version={version}", "-f", project / "pom.xml", "compiler:compile"], cwd=ROOT.parent, check=True)
    (project / "target/classes").rename(stage / classes)
    shutil.rmtree(project)


def seed_repository(seed, repository):
    """Copy only cached external artifacts into an independent preparation repository."""
    seed = Path(seed).resolve(strict=True)
    repository = Path(repository).resolve()
    if repository.is_relative_to(seed):
        raise ValueError("The seed repository cannot contain the preparation directory")
    def exclude_project(path, names):
        return ["zooglass"] if Path(path) == seed / "io" else []
    shutil.copytree(seed, repository, ignore=exclude_project)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=Path, help="Copy cached external Maven dependencies into the isolated repository")
    parser.add_argument("--version", default=DEFAULT_VERSION)
    options = parser.parse_args()
    version = validate_version(options.version)
    artifact = artifact_name(version)
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=OUTPUT.parent) as work:
        stage = Path(work) / "proof"
        stage.mkdir()
        repository = Path(work) / "repository"
        if options.seed:
            seed_repository(options.seed, repository)

        entries = approved_entries()
        write_archive(stage / artifact, entries)
        (stage / "pom.xml").write_bytes(render_pom(version))
        (stage / "coordinates.json").write_text(json.dumps({"groupId": GROUP, "artifactId": NAME, "version": version}, sort_keys=True), encoding="utf-8")
        prepare_consumer(stage, repository, version)
        if OUTPUT.exists():
            shutil.rmtree(OUTPUT)
        stage.rename(OUTPUT)
        print(f"Prepared {len(entries)} archive entries and an isolated consumer in {OUTPUT}")


if __name__ == "__main__":
    main()

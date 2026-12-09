#!/usr/bin/env python3
"""Explicit two-clean-build preparation. No signing, upload, tagging or publication."""
import argparse
import json
import os
import re
import platform
import zlib
from pathlib import Path
import subprocess
import sys
import tempfile

from coordinates import validate_version
from prepare import seed_repository
from release import REPOSITORY, ROOT, compare_candidates, source_identity


def command(args, cwd=None, capture=False):
    return subprocess.run(list(map(str, args)), cwd=cwd, check=True, text=True,
                          stdout=subprocess.PIPE if capture else None,
                          stderr=subprocess.STDOUT if capture else None).stdout


def toolchain():
    java_output = command(["java", "-XshowSettings:properties", "-version"], capture=True)
    java = next(line for line in java_output.splitlines() if re.search(r'version "[0-9]', line))
    java_version = re.search(r'version "([^"]+)"', java).group(1)
    java_home = re.search(r"java.home = (.+)", java_output).group(1).strip()
    javac = command(["javac", "-version"], capture=True).strip()
    javadoc = command(["javadoc", "--version"], capture=True).strip()
    wrapper = ROOT.parent / ("mvnw.cmd" if os.name == "nt" else "mvnw")
    output = command([wrapper, "--version"], cwd=ROOT.parent, capture=True)
    output = re.sub(r"\x1b\[[0-9;]*m", "", output)
    maven = next(line for line in output.splitlines() if "Apache Maven" in line)
    maven_java = re.search(r"Java version: ([^,]+).*runtime: (.+)", output)
    if (not re.fullmatch(r"25(?:[.][0-9]+)*(?:[+_-].*)?", java_version)
            or javac != "javac " + java_version or javadoc != "javadoc " + java_version
            or not maven_java or maven_java.group(1) != java_version
            or Path(maven_java.group(2).strip()).resolve() != Path(java_home).resolve()):
        raise ValueError("java, javac, javadoc and Maven must use the same JDK 25")
    return {"java": java, "javaHome": str(Path(java_home).resolve()), "javac": javac,
            "javadoc": javadoc, "maven": maven, "python": sys.version.split()[0],
            "zlib": zlib.ZLIB_RUNTIME_VERSION, "platform": platform.system() + "/" + platform.machine()}


def build_one(checkout, destination, commit, version, seed, offline, tools, build_properties=()):
    # A local no-hardlink clone has neither ignored build outputs nor untracked source files.
    command(["git", "clone", "--quiet", "--no-hardlinks", "--no-checkout", REPOSITORY, checkout])
    command(["git", "checkout", "--quiet", "--detach", commit], cwd=checkout)
    component = checkout / "zooglass"
    wrapper = component / ("mvnw.cmd" if os.name == "nt" else "mvnw")
    repository = checkout.with_name(checkout.name + "-maven")
    if seed:
        seed_repository(seed, repository)
    else:
        repository.mkdir()
    args = [wrapper, "--batch-mode", f"-Dmaven.repo.local={repository}"]
    if offline:
        args.append("--offline")
    args.extend(build_properties)
    args.extend(["clean", "package", "-DskipTests"])
    command(args, cwd=component)
    # Generate provenance within the exact clean checkout after its successful build.
    code = """
import json
from pathlib import Path
from release import source_identity, digest
from artifact import SERVICE, RUNTIME
Path('target').mkdir(exist_ok=True)
Path('target/release-build.json').write_text(json.dumps({
 'format':1,'preparation':'clean-service-build','source':source_identity(),
 'inputs':{'service.jar':digest(SERVICE),'runtime.jar':digest(RUNTIME)},
 'tools':json.loads(__import__('os').environ['ZOOGLASS_RELEASE_TOOLS'])
},sort_keys=True),encoding='utf-8')
"""
    environment = dict(os.environ, ZOOGLASS_RELEASE_TOOLS=json.dumps(tools))
    subprocess.run([sys.executable, "-c", code], cwd=component / "embedded", env=environment, check=True)
    prepare = [sys.executable, "embedded/prepare.py", "--version", version]
    prepare.extend(["--seed", repository])
    environment = dict(os.environ)
    if offline:
        environment["MAVEN_ARGS"] = "--offline"
    subprocess.run(list(map(str, prepare)), cwd=component, env=environment, check=True)
    assemble = """
from pathlib import Path
from release import assemble
assemble(Path('target/proof'), Path(__import__('sys').argv[1]), Path('target/release-build.json'), __import__('sys').argv[2])
"""
    command([sys.executable, "-c", assemble, destination, version], cwd=component / "embedded")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", required=True)
    parser.add_argument("--output", type=Path, default=ROOT / "target/release-candidate")
    parser.add_argument("--seed", type=Path, help="Cached external Maven artifacts for isolated consumers")
    parser.add_argument("--offline", action="store_true")
    args = parser.parse_args()
    version = validate_version(args.version, release=True)
    identity = source_identity()
    tools = toolchain()
    output = args.output.resolve()
    if output.exists():
        raise ValueError("Release output already exists; choose a new directory")
    seed = args.seed.resolve(strict=True) if args.seed else None
    output.parent.mkdir(parents=True, exist_ok=True)
    # Keep failed preparation separate from any previously frozen candidate.
    with tempfile.TemporaryDirectory(dir=output.parent, prefix="release-preparation-") as temporary:
        work = Path(temporary)
        staged = work / "result"
        staged.mkdir()
        for label in ["first", "second"]:
            build_one(work / (label + "-checkout"), staged / label, identity["commit"], version, seed, args.offline, tools)
        if source_identity() != identity or toolchain() != tools:
            raise ValueError("Source or toolchain changed during release preparation")
        report = compare_candidates(staged / "first", staged / "second")
        (staged / "reproducibility.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        staged.rename(output)
    print(f"Prepared matching unsigned candidates in {output}; not signed or published")


if __name__ == "__main__":
    main()

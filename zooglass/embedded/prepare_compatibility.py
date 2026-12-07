#!/usr/bin/env python3
"""Explicitly freeze or import a pinned baseline and compile its consumer for a candidate."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import tempfile

from artifact import ROOT
from coordinates import artifact_name
from release import verify_candidate
from compatibility import api_inventory, run_probe, check_runtime_tools
from compatibility_manifest import digest, inventory, verify_baseline, write_json

PROBE_SOURCE = ROOT / "compatibility/CompatibilityProbe.java"


def compile_probe(source, libraries, destination):
    subprocess.run(["javac", "--release", "25", "-proc:none", "-cp", str(Path(libraries) / "*"),
                    "-d", str(destination), str(source)], check=True)


def freeze_baseline(candidate, destination):
    """Create first-release evidence with the copied baseline binary, never the candidate classpath."""
    candidate, destination = Path(candidate), Path(destination)
    value = verify_candidate(candidate)
    destination.mkdir()
    shutil.copyfile(candidate / "manifest.json", destination / "candidate.json")
    shutil.copytree(candidate / "proof/lib", destination / "lib")
    (destination / "consumer").mkdir()
    source = destination / "consumer/CompatibilityProbe.java"
    shutil.copyfile(PROBE_SOURCE, source)
    compile_probe(source, destination / "lib", destination / "classes")
    library = destination / "lib" / artifact_name(value["coordinates"]["version"])
    write_json(destination / "api.json", api_inventory(library))
    (destination / "stores").mkdir()
    creation = run_probe(destination / "classes", destination / "lib", destination / "stores/state.sqlite", "create")
    write_json(destination / "creation.json", creation)
    write_json(destination / "manifest.json", {"format": 1, "kind": "embedded-compatibility-baseline",
               "candidateManifestSha256": digest(destination / "candidate.json"), "files": inventory(destination)})
    pin = digest(destination / "manifest.json")
    verify_baseline(destination, pin)
    return pin


def prepare_compatibility(candidate, output, baseline=None, baseline_sha256=None):
    candidate, output = Path(candidate).resolve(), Path(output).resolve()
    if output.exists():
        raise ValueError("Compatibility output already exists; choose a new directory")
    if (baseline is None) != (baseline_sha256 is None):
        raise ValueError("Supply both --baseline and its independently retained --baseline-sha256")
    if output.is_relative_to(candidate):
        raise ValueError("Compatibility preparation must not modify the candidate")
    current = verify_candidate(candidate)
    check_runtime_tools(current["tools"])
    compiler = subprocess.check_output(["javac", "-version"], text=True).strip()
    if compiler != current["tools"]["javac"]:
        raise ValueError("Compatibility compilation must use the candidate's recorded compiler")
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent, prefix="compatibility-preparation-") as temporary:
        staged = Path(temporary) / "evidence"
        staged.mkdir()
        if baseline is None:
            baseline_sha256 = freeze_baseline(candidate, staged / "baseline")
        else:
            baseline = Path(baseline).resolve()
            if output.is_relative_to(baseline):
                raise ValueError("Preparation must not modify the baseline")
            verify_baseline(baseline, baseline_sha256)
            shutil.copytree(baseline, staged / "baseline")
        # This second compilation is intentionally independent of the baseline class files.
        compile_probe(staged / "baseline/consumer/CompatibilityProbe.java", candidate / "proof/lib", staged / "recompiled")
        write_json(staged / "candidate-api.json", api_inventory(candidate / "payload" / artifact_name(current["coordinates"]["version"])))
        files = {"recompiled/" + name: value for name, value in inventory(staged / "recompiled").items()}
        files["candidate-api.json"] = digest(staged / "candidate-api.json")
        write_json(staged / "manifest.json", {"format": 1, "baselineSha256": baseline_sha256,
                   "candidateManifestSha256": digest(candidate / "manifest.json"), "compiler": compiler, "files": files})
        verify_candidate(candidate)
        verify_baseline(staged / "baseline", baseline_sha256)
        staged.rename(output)
    return {"format": 1, "baselineManifestSha256": baseline_sha256,
            "candidateManifestSha256": digest(candidate / "manifest.json"),
            "preparedManifestSha256": digest(output / "manifest.json")}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidate", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--baseline", type=Path)
    parser.add_argument("--baseline-sha256")
    parser.add_argument("--reference", type=Path, help="Store the baseline hash outside prepared evidence; retain independently")
    args = parser.parse_args()
    reference = args.reference or args.output.with_name(args.output.name + "-reference.json")
    reference = reference.resolve()
    protected = [args.output.resolve(), args.candidate.resolve()]
    if args.baseline:
        protected.append(args.baseline.resolve())
    if any(reference == path or reference.is_relative_to(path) for path in protected) or reference.exists():
        raise ValueError("Reference must be a new file outside candidate, baseline and prepared evidence")
    result = prepare_compatibility(args.candidate, args.output, args.baseline, args.baseline_sha256)
    write_json(reference, result)
    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()

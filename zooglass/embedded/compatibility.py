#!/usr/bin/env python3
"""Verify frozen consumer and storage compatibility using prepared artifacts only."""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
from zipfile import ZipFile

from artifact import EXTERNAL
from coordinates import artifact_name
from output_compatibility import OUTPUT_POLICY, classified_output
from registration_compatibility import classified_registration
from published_baselines import published_baseline
from release import verify_candidate
from compatibility_manifest import digest, verify_baseline, verify_preparation, write_json


PROBE = "example.CompatibilityProbe"


def api_inventory(archive):
    """Inspect public bytecode signatures, including nested records and enum constants."""
    with ZipFile(archive) as library:
        names = sorted(name[:-6].replace("/", ".") for name in library.namelist()
                       if name.startswith("io/zooglass/embedded/") and name.endswith(".class")
                       and not name.endswith("package-info.class"))
    if not names:
        raise ValueError("Library has no supported API classes")
    output = subprocess.check_output(["javap", "-protected", "-s", "-constants", "-classpath", str(archive), *names], text=True)
    classes = {}
    current, lines = None, []
    for raw in output.splitlines():
        line = raw.strip()
        if not line or line.startswith("Compiled from "):
            continue
        if line.endswith("{") and re.search(r"\b(class|interface)\b", line):
            match = re.search(r"\b(?:class|interface)\s+([\w.$]+)", line)
            current = match.group(1) if line.startswith(("public ", "protected ")) else None
            lines = [line] if current else []
        elif line == "}":
            if current:
                classes[current] = lines
            current, lines = None, []
        elif current:
            lines.append(line)
    if not classes:
        raise ValueError("No public embedded signatures found")
    # Preserve javap's member order: record accessor/component and enum constant order matter.
    result = {"format": 1, "namespace": "io.zooglass.embedded", "classes": classes}
    validate_api_inventory(result)
    return result


def validate_api_inventory(value):
    if set(value) != {"format", "namespace", "classes"} or value["format"] != 1 \
            or value["namespace"] != "io.zooglass.embedded" or not value["classes"]:
        raise ValueError("Invalid supported API inventory")
    for name, lines in value["classes"].items():
        if not name.startswith("io.zooglass.embedded.") or not lines or any(not isinstance(line, str) for line in lines):
            raise ValueError("Invalid supported API class")
        for line in lines:
            if line.startswith("descriptor:"):
                types = [item.replace("/", ".") for item in re.findall(r"L([^;]+);", line)]
            else:
                # Constant text is data, not a signature; generic arguments and throws are types.
                declaration = re.sub(r'"(?:\\.|[^"\\])*"', '""', line)
                types = re.findall(r"[A-Za-z_$][\w$]*(?:\.[A-Za-z_$][\w$]*)+", declaration)
            for exposed in types:
                if not exposed.startswith("java.") and exposed not in value["classes"]:
                    raise ValueError("Supported API exposes an internal or external type: " + exposed)


def compare_api(baseline, candidate, *, baseline_sha256=None, candidate_version=None):
    validate_api_inventory(baseline)
    validate_api_inventory(candidate)
    if baseline == candidate:
        return "exact public signatures"
    if classified_output(baseline, candidate, baseline_sha256, candidate_version):
        return OUTPUT_POLICY
    if classified_registration(baseline, candidate, baseline_sha256, candidate_version):
        return "classified 0.1.2-to-0.1.3 registration addition; all prior declarations unchanged"
    raise ValueError("Supported API changed; classify compatibility before proceeding")


def run_probe(classes, libraries, database, mode):
    classpath = os.pathsep.join([str(classes), str(Path(libraries) / "*")])
    result = subprocess.run(["java", "--enable-native-access=ALL-UNNAMED", "-cp", classpath,
                             PROBE, str(database), mode], capture_output=True, text=True, timeout=60)
    if result.returncode:
        raise ValueError("Compatibility consumer failed: " + result.stdout + result.stderr)
    try:
        report = json.loads(result.stdout)
    except json.JSONDecodeError as failure:
        raise ValueError("Compatibility consumer did not produce its expected evidence") from failure
    expected = {"mode": mode, "assertionsPassed": True, "baselineVersion": 7, "finalVersion": 7 if mode == "create" else 13}
    if report != expected:
        raise ValueError("Compatibility consumer evidence differs: " + result.stdout)
    return report


def check_runtime_tools(tools):
    version = subprocess.run(["java", "-version"], capture_output=True, text=True, check=True)
    runtime = next((line for line in (version.stdout + version.stderr).splitlines()
                    if re.search(r'version "[0-9]', line)), None)
    inspector = subprocess.check_output(["javap", "-version"], text=True).strip()
    if runtime != tools["java"] or "javac " + inspector != tools["javac"]:
        raise ValueError("Compatibility verification must use the candidate's recorded Java toolchain")
    return runtime


def verify_compatibility(candidate, prepared, expected_baseline_sha256, expected_prepared_sha256):
    candidate, prepared = Path(candidate), Path(prepared)
    current = verify_candidate(candidate)
    runtime = check_runtime_tools(current["tools"])
    baseline = prepared / "baseline"
    manifest, previous = verify_baseline(baseline, expected_baseline_sha256)
    preparation = verify_preparation(prepared, digest(candidate / "manifest.json"), expected_baseline_sha256, expected_prepared_sha256)
    if preparation["compiler"] != current["tools"]["javac"]:
        raise ValueError("Prepared compiler differs from candidate toolchain")
    current_jar = candidate / "payload" / artifact_name(current["coordinates"]["version"])
    previous_jar = baseline / "lib" / artifact_name(previous["coordinates"]["version"])
    current_api = api_inventory(current_jar)
    previous_api = api_inventory(previous_jar)
    if json.loads((baseline / "api.json").read_text(encoding="utf-8")) != previous_api:
        raise ValueError("Frozen API inventory differs from its baseline binary")
    if json.loads((prepared / "candidate-api.json").read_text(encoding="utf-8")) != current_api:
        raise ValueError("Prepared API inventory differs from candidate")
    published = published_baseline(previous, expected_baseline_sha256)
    api_policy = compare_api(previous_api, current_api,
                             baseline_sha256=expected_baseline_sha256,
                             candidate_version=current["coordinates"]["version"])
    if current["dependencies"] != previous["dependencies"]:
        raise ValueError("Dependency bytes changed; explicit requalification is required")
    results = {}
    with tempfile.TemporaryDirectory() as temporary:
        for label, classes in [("binary", baseline / "classes"), ("source", prepared / "recompiled")]:
            database = Path(temporary) / (label + ".sqlite")
            shutil.copyfile(baseline / "stores/state.sqlite", database)
            results[label] = run_probe(classes, candidate / "proof/lib", database, "reopen")
    # The frozen inputs and store are never the writable verification target.
    verify_baseline(baseline, expected_baseline_sha256)
    same = previous["source"]["commit"] == current["source"]["commit"] and previous["payload"] == current["payload"]
    return {"format": 1, "status": "passed", "qualification": "published-release-baseline" if published else
            ("first-release-self-baseline" if same else "candidate-comparison"),
            "publishedReleaseCompatibility": published, "javaRuntime": runtime, "baselineManifestSha256": expected_baseline_sha256,
            "candidateManifestSha256": digest(candidate / "manifest.json"),
            "preparedManifestSha256": expected_prepared_sha256,
            "baseline": {"coordinates": previous["coordinates"], "sourceCommit": previous["source"]["commit"]},
            "candidate": {"coordinates": current["coordinates"], "sourceCommit": current["source"]["commit"]},
            "apiPolicy": api_policy,
            "storePolicy": "baseline-to-candidate only; reopen before retries and continued writes",
            "results": results}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidate", type=Path, required=True)
    parser.add_argument("--prepared", type=Path, required=True)
    parser.add_argument("--baseline-sha256", required=True)
    parser.add_argument("--prepared-sha256", required=True)
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    result = verify_compatibility(args.candidate, args.prepared, args.baseline_sha256, args.prepared_sha256)
    if args.report:
        report = args.report.resolve()
        for protected in [args.candidate.resolve(), args.prepared.resolve()]:
            if report == protected or report.is_relative_to(protected):
                raise ValueError("Report must be outside frozen candidate and prepared evidence")
        write_json(report, result)
    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()

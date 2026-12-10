#!/usr/bin/env python3
"""Verify explicitly downloaded release artifacts and prepared consumers, without network or builds."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
from zipfile import ZipFile

from artifact import ROOT
from central import PUBLIC_REPOSITORY, staged_repository_url
from compatibility_manifest import check_pin, inventory
from release import digest, verify_candidate
from release_bundle import verify_bundle
from publisher_environment import child_environment


def source_url(phase, deployment_id):
    if phase == "staged" and deployment_id:
        return staged_repository_url(deployment_id)
    if phase == "published" and deployment_id is None:
        return PUBLIC_REPOSITORY
    raise ValueError("Expected a staged deployment ID or published Central source")


def report_identity(bundle, deployment_id, phase):
    candidate = bundle["candidateManifestSha256"]
    return {"format": 1, "status": "passed", "phase": phase,
            "repository": source_url(phase, deployment_id), "deploymentId": deployment_id,
            "bundleSha256": bundle["bundleSha256"], "candidateManifestSha256": candidate,
            "payload": bundle["payload"], "consumerChecks": 11, "localFixture": False}


def verify_remote_report(report_path, expected_sha256, bundle_manifest, deployment_id, phase):
    """An independently retained report pin is the approval boundary, not a self-hash."""
    check_pin(expected_sha256)
    if digest(report_path) != expected_sha256:
        raise ValueError("Remote consumer report differs from the approved hash")
    report = json.loads(Path(report_path).read_text(encoding="utf-8"))
    expected = report_identity(bundle_manifest, deployment_id, phase)
    if set(report) != set(expected) | {"dependencies", "preparationSha256"}:
        raise ValueError("Unexpected remote consumer report fields")
    if any(report.get(key) != value for key, value in expected.items()):
        raise ValueError("Remote consumer report describes a different release or deployment")
    check_pin(report["preparationSha256"])
    if report["dependencies"] != bundle_manifest["dependencies"]:
        raise ValueError("Remote consumer dependency evidence differs")
    return report


def verify_remote(candidate, bundle_dir, bundle_sha, keyring, fingerprint, prepared, prepared_sha):
    candidate, bundle_dir, prepared = map(Path, (candidate, bundle_dir, prepared))
    current = verify_candidate(candidate)
    bundle = verify_bundle(bundle_dir, bundle_sha, keyring, fingerprint)
    if digest(candidate / "manifest.json") != bundle["candidateManifestSha256"]:
        raise ValueError("Remote qualification candidate differs from signed bundle")
    check_pin(prepared_sha)
    if digest(prepared / "manifest.json") != prepared_sha:
        raise ValueError("Remote preparation differs from independently retained hash")
    manifest = json.loads((prepared / "manifest.json").read_text(encoding="utf-8"))
    if set(manifest) != {"format", "phase", "deploymentId", "repository", "localFixture", "bundleSha256", "files"} or manifest["format"] != 1:
        raise ValueError("Unexpected remote preparation manifest")
    expected_source = source_url(manifest["phase"], manifest["deploymentId"])
    if manifest["localFixture"] is True:
        if not manifest["repository"].startswith("http://127.0.0.1:"):
            raise ValueError("Local fixture must use loopback")
        expected_source = manifest["repository"]
    elif manifest["localFixture"] is not False:
        raise ValueError("Invalid local fixture marker")
    if manifest["bundleSha256"] != bundle["bundleSha256"] or manifest["repository"] != expected_source:
        raise ValueError("Remote preparation describes a different release or source")
    if manifest["files"] != inventory(prepared, {"manifest.json"}):
        raise ValueError("Changed remote preparation evidence")
    if {p.name for p in prepared.iterdir()} != {"downloads", "proof", "manifest.json"}:
        raise ValueError("Unexpected remote preparation inventory")
    with ZipFile(bundle_dir / "bundle.zip") as archive:
        downloaded = inventory(prepared / "downloads")
        if set(downloaded) != set(archive.namelist()):
            raise ValueError("Missing or extra downloaded release artifacts")
        for name in archive.namelist():
            if (prepared / "downloads" / name).read_bytes() != archive.read(name):
                raise ValueError("Downloaded artifact differs from signed release bundle")
    # Every retained class and library must equal the qualified candidate. The
    # preparation step resolved libraries remotely; verification never substitutes them.
    if inventory(prepared / "proof") != inventory(candidate / "proof"):
        raise ValueError("Remote consumer classes or resolved dependencies differ")
    result = subprocess.run([sys.executable, str(ROOT / "verify.py"), "--prepared", str(prepared / "proof"),
                             "--inputs", str(candidate / "inputs")], capture_output=True, text=True, timeout=180, env=child_environment())
    if result.returncode != 0:
        raise ValueError("Downloaded-artifact consumer verification failed\n" + result.stdout + result.stderr)
    report = report_identity(bundle, manifest["deploymentId"], manifest["phase"])
    report.update(dependencies=current["dependencies"], preparationSha256=prepared_sha)
    if manifest["localFixture"]:
        report.update(status="fixture-passed", localFixture=True, repository=manifest["repository"])
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ["candidate", "bundle", "keyring", "prepared", "report"]:
        parser.add_argument("--" + name, type=Path, required=True)
    for name in ["bundle-manifest-sha256", "fingerprint", "prepared-sha256"]:
        parser.add_argument("--" + name, required=True)
    args = parser.parse_args()
    for directory in [args.candidate, args.bundle, args.prepared]:
        if args.report.resolve().is_relative_to(directory.resolve()):
            raise ValueError("Report must be outside immutable evidence")
    if args.report.exists():
        raise ValueError("Use a new report path")
    result = verify_remote(args.candidate, args.bundle, args.bundle_manifest_sha256, args.keyring,
                           args.fingerprint, args.prepared, args.prepared_sha256)
    args.report.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print("Verified remote consumers; report SHA-256: " + digest(args.report))


if __name__ == "__main__":
    main()

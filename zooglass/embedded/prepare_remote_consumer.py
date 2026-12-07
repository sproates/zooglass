#!/usr/bin/env python3
"""Explicitly download signed artifacts and resolve consumers. Never builds the service or publishes."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
from xml.sax.saxutils import escape
from zipfile import ZipFile

from artifact import ROOT
from central import CentralClient
from compatibility_manifest import inventory
from coordinates import artifact_name
from prepare import seed_repository
from release import digest, verify_candidate
from release_bundle import verify_bundle
from remote_consumer import source_url
from remote_repository import maven_gateway


DEPENDENCY_PLUGIN = "org.apache.maven.plugins:maven-dependency-plugin:3.9.0:copy-dependencies"


def settings_xml(repository):
    return f'''<settings xmlns="http://maven.apache.org/SETTINGS/1.0.0">
      <profiles><profile><id>release</id><repositories><repository><id>release-source</id>
      <url>{escape(repository)}</url><releases><enabled>true</enabled><checksumPolicy>fail</checksumPolicy></releases>
      <snapshots><enabled>false</enabled></snapshots></repository></repositories></profile></profiles>
      <activeProfiles><activeProfile>release</activeProfile></activeProfiles></settings>'''


def check_resolution(repository, version, candidate):
    location = repository / "io/zooglass/zooglass-embedded" / version
    markers = (location / "_remote.repositories").read_text(encoding="utf-8")
    for name in [artifact_name(version), f"zooglass-embedded-{version}.pom"]:
        if name + ">release-source=" not in markers.splitlines():
            raise ValueError("Embedded artifact did not resolve from the specific release source")
        if (location / name).read_bytes() != (candidate / "payload" / name).read_bytes():
            raise ValueError("Resolved Maven artifact differs from the candidate")
    if {p.name for p in (repository / "io/zooglass").iterdir()} != {"zooglass-embedded"}:
        raise ValueError("Unexpected project artifact in isolated Maven repository")


def prepare_remote(candidate, bundle_dir, bundle_sha, keyring, fingerprint, output, phase,
                   deployment_id=None, seed=None, client=None, repository_override=None):
    """repository_override exists only for explicit local HTTP fixture preparation."""
    candidate, bundle_dir, output = map(lambda path: Path(path).resolve(), (candidate, bundle_dir, output))
    current = verify_candidate(candidate)
    bundle = verify_bundle(bundle_dir, bundle_sha, keyring, fingerprint)
    if digest(candidate / "manifest.json") != bundle["candidateManifestSha256"]:
        raise ValueError("Candidate differs from signed bundle")
    repository_url = source_url(phase, deployment_id)
    if repository_override is not None:
        if client is None or not repository_override.startswith("http://127.0.0.1:"):
            raise ValueError("Only explicit loopback fixture preparation can override the repository")
        if os.environ.get("ZOOGLASS_CENTRAL_TOKEN"):
            raise ValueError("Do not use publisher credentials for local fixture preparation")
    reference = output.with_name(output.name + "-reference.json")
    if output.exists() or reference.exists():
        raise ValueError("Use new preparation and reference paths")
    for protected in [candidate, bundle_dir]:
        if output.is_relative_to(protected) or protected.is_relative_to(output):
            raise ValueError("Remote preparation must be separate from frozen candidate and bundle")
    client = client or CentralClient()
    output.parent.mkdir(parents=True, exist_ok=True)
    version = current["coordinates"]["version"]
    with tempfile.TemporaryDirectory(dir=output.parent) as temporary:
        work = Path(temporary)
        stage = work / "prepared"
        downloads = stage / "downloads"
        downloads.mkdir(parents=True)
        with ZipFile(bundle_dir / "bundle.zip") as archive:
            entries = {name: archive.read(name) for name in archive.namelist()}
            for name in archive.namelist():
                data = client.download_staged(deployment_id, name) if phase == "staged" else client.download_public(name)
                if data != archive.read(name):
                    raise ValueError("Downloaded artifact differs from the signed bundle")
                destination = downloads / name
                destination.parent.mkdir(parents=True, exist_ok=True)
                destination.write_bytes(data)
        repository = work / "repository"
        if seed:
            seed_repository(seed, repository)
        else:
            repository.mkdir()
        settings = work / "settings.xml"
        # Isolate global and user Maven settings; never install the candidate locally.
        global_settings = work / "global-settings.xml"
        global_settings.write_text('<settings xmlns="http://maven.apache.org/SETTINGS/1.0.0"/>', encoding="utf-8")
        proof = stage / "proof"
        shutil.copytree(candidate / "proof", proof)
        shutil.rmtree(proof / "lib")
        wrapper = ROOT.parent / ("mvnw.cmd" if os.name == "nt" else "mvnw")
        command = [str(wrapper), "--batch-mode", "--no-transfer-progress", "-s", str(settings), "-gs", str(global_settings),
                   f"-Dmaven.repo.local={repository}", f"-Dzooglass.embedded.version={version}",
                   "-f", str(ROOT / "consumer/pom.xml"), DEPENDENCY_PLUGIN,
                   "-DincludeScope=runtime", f"-DoutputDirectory={proof / 'lib'}"]
        download = (lambda name: client.download_staged(deployment_id, name)) if phase == "staged" else client.download_public
        environment = dict(os.environ)
        environment.pop("ZOOGLASS_CENTRAL_TOKEN", None)
        with maven_gateway(entries, download) as (gateway_url, gateway):
            settings.write_text(settings_xml(gateway_url), encoding="utf-8")
            settings.chmod(0o600)
            result = subprocess.run(command, cwd=ROOT.parent, env=environment, capture_output=True, timeout=180)
            if result.returncode:
                raise ValueError("Remote Maven resolution failed; inspect publisher access and dependency availability")
            prefix = "io/zooglass/zooglass-embedded/" + version + "/"
            required = {prefix + artifact_name(version), prefix + f"zooglass-embedded-{version}.pom"}
            if not required.issubset(gateway.fetched):
                raise ValueError("Maven did not retrieve the artifact and POM through the release gateway")
        check_resolution(repository, version, candidate)
        if inventory(proof / "lib") != inventory(candidate / "proof/lib"):
            raise ValueError("Remotely resolved dependencies differ from the qualified candidate")
        manifest = {"format": 1, "phase": phase, "deploymentId": deployment_id,
                    "repository": repository_override or repository_url, "localFixture": repository_override is not None,
                    "bundleSha256": bundle["bundleSha256"], "files": inventory(stage)}
        (stage / "manifest.json").write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        # Recheck immutable inputs before promoting the preparation output.
        verify_candidate(candidate)
        verify_bundle(bundle_dir, bundle_sha, keyring, fingerprint)
        stage.rename(output)
    reference.write_text(json.dumps({"format": 1, "preparedManifestSha256": digest(output / "manifest.json")}, indent=2) + "\n", encoding="utf-8")
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ["candidate", "bundle", "keyring", "output"]:
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--seed", type=Path)
    parser.add_argument("--bundle-manifest-sha256", required=True)
    parser.add_argument("--fingerprint", required=True)
    parser.add_argument("--phase", choices=["staged", "published"], required=True)
    parser.add_argument("--deployment-id")
    args = parser.parse_args()
    prepare_remote(args.candidate, args.bundle, args.bundle_manifest_sha256, args.keyring, args.fingerprint,
                   args.output, args.phase, args.deployment_id, args.seed)
    print("Prepared remote artifacts and isolated consumers; run offline verification separately")


if __name__ == "__main__":
    main()

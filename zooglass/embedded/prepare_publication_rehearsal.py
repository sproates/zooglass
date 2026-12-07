#!/usr/bin/env python3
"""Explicit real-signature and HTTP/Maven rehearsal using a disposable identity, never Central."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from compatibility_manifest import write_json
from release import digest
from release_bundle import freeze_bundle, gpg


ROOT = Path(__file__).resolve().parent


def validate_destination(output, protected_paths):
    output = Path(output).resolve()
    for path in protected_paths:
        protected = Path(path).resolve()
        if output.is_relative_to(protected) or protected.is_relative_to(output):
            raise ValueError("Rehearsal output must be separate from immutable inputs and seed")
    if output.exists():
        raise ValueError("Use a new rehearsal output directory")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ["candidate", "second-candidate", "prepared", "release-notes", "output", "seed"]:
        parser.add_argument("--" + name, type=Path, required=True)
    for name in ["baseline-sha256", "prepared-sha256"]:
        parser.add_argument("--" + name, required=True)
    args = parser.parse_args()
    if os.environ.get("ZOOGLASS_CENTRAL_TOKEN"):
        raise ValueError("Unset publisher credentials before local rehearsal")
    validate_destination(args.output, [args.candidate, args.second_candidate, args.prepared, args.seed])
    args.output.mkdir(parents=True, exist_ok=False)
    with tempfile.TemporaryDirectory(prefix="zg-rehearsal-", dir="/tmp") as temporary:
        home = Path(temporary)
        home.chmod(0o700)
        try:
            subprocess.run(["gpg", "--homedir", str(home), "--batch", "--pinentry-mode", "loopback", "--passphrase", "",
                            "--quick-generate-key", "ZooGlass REHEARSAL ONLY <test@example.invalid>",
                            "ed25519", "sign", "1d"], check=True, timeout=60)
            listing = gpg(home, "--with-colons", "--list-keys").decode()
            fingerprint = next(line.split(":")[9] for line in listing.splitlines() if line.startswith("fpr:"))
            freeze_bundle(args.candidate, args.second_candidate, args.prepared, args.baseline_sha256,
                          args.prepared_sha256, args.release_notes, args.output / "bundle", home, fingerprint)
        finally:
            subprocess.run(["gpgconf", "--homedir", str(home), "--kill", "gpg-agent"], check=False, timeout=15)
    bundle = args.output / "bundle"
    manifest_sha = digest(bundle / "manifest.json")
    for phase in ["staged", "published"]:
        subprocess.run([sys.executable, str(ROOT / "prepare_remote_fixture.py"),
                        "--candidate", str(args.candidate), "--bundle", str(bundle),
                        "--bundle-manifest-sha256", manifest_sha, "--keyring", str(bundle / "evidence/public-key.asc"),
                        "--fingerprint", fingerprint, "--output", str(args.output / phase),
                        "--seed", str(args.seed), "--phase", phase], check=True, timeout=240)
    write_json(args.output / "reference.json", {"format": 1, "purpose": "local-rehearsal-only",
               "bundleManifestSha256": manifest_sha, "primaryFingerprint": fingerprint,
               "preparations": {phase: digest(args.output / phase / "manifest.json") for phase in ["staged", "published"]}})
    print("Prepared signed candidate and two isolated remote-consumer fixtures; no publication occurred")


if __name__ == "__main__":
    main()

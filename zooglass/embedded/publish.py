#!/usr/bin/env python3
"""Maintainer-only manual staging and promotion of an already signed, pinned bundle."""
import argparse
from contextlib import contextmanager
from hashlib import sha256
import json
import os
from pathlib import Path
from uuid import uuid4

from central import CentralClient, deployment_id
from release_bundle import verify_bundle
from remote_consumer import verify_remote_report


def _write_new(path, value):
    """Exclusive durable records: a crashed/ambiguous mutation cannot silently be replayed."""
    with path.open("x", encoding="utf-8") as output:
        json.dump(value, output, indent=2, sort_keys=True)
        output.write("\n")
        output.flush()
        os.fsync(output.fileno())
    descriptor = os.open(path.parent, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


class Publication:
    def __init__(self, bundle, manifest_sha256, keyring, fingerprint, journal, *, client=None):
        self.bundle_dir = Path(bundle).resolve()
        self.journal = Path(journal).resolve()
        if self.journal.is_relative_to(self.bundle_dir) or self.bundle_dir.is_relative_to(self.journal):
            raise ValueError("Publication journal must be separate from the immutable bundle")
        self.manifest = verify_bundle(self.bundle_dir, manifest_sha256, keyring, fingerprint)
        self.identity = {"format": 1, "bundleManifestSha256": manifest_sha256,
                         "bundleSha256": self.manifest["bundleSha256"], "coordinates": self.manifest["coordinates"]}
        self.client = client or CentralClient()
        self.name = "zooglass-embedded-" + self.manifest["coordinates"]["version"] + "-" + self.manifest["bundleSha256"]

    @contextmanager
    def _locked(self):
        self.journal.mkdir(parents=True, exist_ok=True)
        lock = self.journal / ".lock"
        try:
            # A stale lock deliberately requires human inspection after a crash.
            with lock.open("x", encoding="utf-8") as handle:
                handle.write("Publication command in progress; do not retry a mutation after an ambiguous result.\n")
        except FileExistsError:
            raise ValueError("Publication journal is locked; inspect the prior command before recovery") from None
        try:
            identity = self.journal / "release.json"
            if identity.exists():
                if self._read("release.json") != self.identity:
                    raise ValueError("Journal belongs to a different signed release")
            else:
                if set(path.name for path in self.journal.iterdir()) != {".lock"}:
                    raise ValueError("Cannot initialise a nonempty publication journal")
                _write_new(identity, self.identity)
            yield
        finally:
            lock.unlink()

    def _read(self, name):
        path = self.journal / name
        if path.is_symlink() or not path.is_file():
            raise ValueError("Missing or unsafe publication journal record")
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (ValueError, UnicodeError):
            raise ValueError("Invalid publication journal record") from None

    def _reserve(self, operation, value):
        try:
            _write_new(self.journal / (operation + ".intent.json"), value)
        except FileExistsError:
            raise ValueError("Mutation already attempted; inspect status and reconcile instead of retrying") from None

    def _deployment(self):
        result = self._read("stage.result.json")
        if result.get("bundleSha256") != self.manifest["bundleSha256"]:
            raise ValueError("Staged deployment belongs to a different bundle")
        return deployment_id(result.get("deploymentId"))

    def _status(self, value):
        result = self.client.status(value)
        if result.get("deploymentId") != value or result.get("deploymentName") != self.name:
            raise ValueError("Portal deployment identity does not match this signed bundle")
        coordinates = self.manifest["coordinates"]
        purl = "pkg:maven/" + coordinates["groupId"] + "/" + coordinates["artifactId"] + "@" + coordinates["version"]
        # Central can clear coordinates after promotion. Keep the observed empty
        # list, while still rejecting any explicit coordinates for another release.
        purls = result.get("purls")
        cleared_after_promotion = purls == [] and result["deploymentState"] in {"PUBLISHING", "PUBLISHED"}
        if purls is not None and purls != [purl] and not cleared_after_promotion:
            raise ValueError("Portal deployment coordinates do not match this release")
        _write_new(self.journal / ("status-" + uuid4().hex + ".json"), result)
        return result

    def stage(self, approved_bundle_sha256):
        if approved_bundle_sha256 != self.manifest["bundleSha256"]:
            raise ValueError("Staging approval must name this exact signed bundle hash")
        with self._locked():
            if (self.journal / "stage.result.json").exists():
                raise ValueError("Bundle is already staged; inspect the recorded deployment")
            bundle = (self.bundle_dir / "bundle.zip").read_bytes()
            if sha256(bundle).hexdigest() != self.manifest["bundleSha256"]:
                raise ValueError("Bundle changed after verification")
            self._reserve("stage", {**self.identity, "deploymentName": self.name})
            value = self.client.upload(bundle, self.name)
            result = {"deploymentId": deployment_id(value), "bundleSha256": self.manifest["bundleSha256"]}
            _write_new(self.journal / "stage.result.json", result)
            return result

    def reconcile(self, value):
        """Adopt a manually identified upload after a lost response, without uploading again."""
        value = deployment_id(value)
        with self._locked():
            intent = self._read("stage.intent.json")
            if intent != {**self.identity, "deploymentName": self.name}:
                raise ValueError("Upload intent does not match this release")
            if (self.journal / "stage.result.json").exists():
                raise ValueError("Upload already has a recorded deployment")
            self._status(value)
            result = {"deploymentId": value, "bundleSha256": self.manifest["bundleSha256"], "reconciled": True}
            _write_new(self.journal / "stage.result.json", result)
            return result

    def status(self):
        with self._locked():
            return self._status(self._deployment())

    def promote(self, approved_bundle_sha256, approved_deployment_id, report, report_sha256):
        if approved_bundle_sha256 != self.manifest["bundleSha256"]:
            raise ValueError("Publication approval must name this exact signed bundle hash")
        approved_deployment_id = deployment_id(approved_deployment_id)
        with self._locked():
            value = self._deployment()
            if value != approved_deployment_id:
                raise ValueError("Publication approval names another deployment")
            if (self.journal / "drop.intent.json").exists() or (self.journal / "promote.intent.json").exists():
                raise ValueError("Deployment mutation already attempted; reconcile its status manually")
            verify_remote_report(report, report_sha256, self.manifest, value, "staged")
            if self._status(value)["deploymentState"] != "VALIDATED":
                raise ValueError("Only a validated deployment can be promoted")
            self._reserve("promote", {**self.identity, "deploymentId": value, "stagedReportSha256": report_sha256})
            self.client.publish(value)
            result = {"deploymentId": value, "publicationRequested": True}
            _write_new(self.journal / "promote.result.json", result)
            return result

    def drop(self):
        with self._locked():
            value = self._deployment()
            if (self.journal / "promote.intent.json").exists() or (self.journal / "drop.intent.json").exists():
                raise ValueError("Deployment mutation already attempted; reconcile its status manually")
            if self._status(value)["deploymentState"] not in {"VALIDATED", "FAILED"}:
                raise ValueError("Only a validated or failed unpublished deployment can be dropped")
            self._reserve("drop", {**self.identity, "deploymentId": value})
            self.client.drop(value)
            result = {"deploymentId": value, "dropRequested": True}
            _write_new(self.journal / "drop.result.json", result)
            return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("bundle", "keyring", "journal"):
        parser.add_argument("--" + name, type=Path, required=True)
    for name in ("bundle-manifest-sha256", "fingerprint"):
        parser.add_argument("--" + name, required=True)
    commands = parser.add_subparsers(dest="command", required=True)
    stage = commands.add_parser("stage")
    stage.add_argument("--approved-bundle-sha256", required=True)
    commands.add_parser("status")
    commands.add_parser("drop")
    reconcile = commands.add_parser("reconcile")
    reconcile.add_argument("--deployment-id", required=True)
    promote = commands.add_parser("promote")
    for name in ("approved-bundle-sha256", "approved-deployment-id", "staged-report-sha256"):
        promote.add_argument("--" + name, required=True)
    promote.add_argument("--staged-report", type=Path, required=True)
    args = parser.parse_args()
    publication = Publication(args.bundle, args.bundle_manifest_sha256, args.keyring, args.fingerprint, args.journal)
    if args.command == "stage":
        result = publication.stage(args.approved_bundle_sha256)
    elif args.command == "reconcile":
        result = publication.reconcile(args.deployment_id)
    elif args.command == "promote":
        result = publication.promote(args.approved_bundle_sha256, args.approved_deployment_id,
                                     args.staged_report, args.staged_report_sha256)
    else:
        result = getattr(publication, args.command)()
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()

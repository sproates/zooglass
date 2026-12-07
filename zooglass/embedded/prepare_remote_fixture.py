#!/usr/bin/env python3
"""Explicit local Maven/download rehearsal. Produces fixture evidence, never publication authority."""
import argparse
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import os
from pathlib import Path
import tempfile
from threading import Thread
from urllib.request import urlopen
from zipfile import ZipFile

from prepare_remote_consumer import prepare_remote
from release_bundle import verify_bundle


class QuietFiles(SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


class FixtureDownloads:
    def __init__(self, repository):
        self.repository = repository

    def download_staged(self, deployment_id, name):
        with urlopen(self.repository + "/" + name, timeout=30) as response:
            return response.read()

    def download_public(self, name):
        return self.download_staged(None, name)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ["candidate", "bundle", "keyring", "output", "seed"]:
        parser.add_argument("--" + name, type=Path, required=True)
    for name in ["bundle-manifest-sha256", "fingerprint"]:
        parser.add_argument("--" + name, required=True)
    parser.add_argument("--phase", choices=["staged", "published"], default="staged")
    args = parser.parse_args()
    if os.environ.get("ZOOGLASS_CENTRAL_TOKEN"):
        raise ValueError("Unset publisher credentials before a local rehearsal")
    verify_bundle(args.bundle, args.bundle_manifest_sha256, args.keyring, args.fingerprint)
    with tempfile.TemporaryDirectory() as temporary:
        with ZipFile(args.bundle / "bundle.zip") as archive:
            # verify_bundle has already enforced the exact safe Maven inventory.
            archive.extractall(temporary)
        server = ThreadingHTTPServer(("127.0.0.1", 0), partial(QuietFiles, directory=temporary))
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            repository = "http://127.0.0.1:" + str(server.server_port)
            prepare_remote(args.candidate, args.bundle, args.bundle_manifest_sha256, args.keyring,
                           args.fingerprint, args.output, args.phase,
                           "12345678-1234-4234-8234-123456789012" if args.phase == "staged" else None,
                           args.seed, FixtureDownloads(repository), repository)
        finally:
            server.shutdown()
            server.server_close()
            thread.join()
    print("Prepared local HTTP/Maven rehearsal; this is not Central release evidence")


if __name__ == "__main__":
    main()

"""Consume explicitly prepared genuine signatures and HTTP/Maven evidence. No builds or downloads."""
import json
import os
from pathlib import Path
import unittest

from remote_consumer import verify_remote, verify_remote_report
from release import digest


ROOT = Path(__file__).resolve().parent
CANDIDATE = Path(os.environ.get("ZOOGLASS_RELEASE_CANDIDATE", ROOT / "target/release-candidate/first"))
REHEARSAL = Path(os.environ.get("ZOOGLASS_PUBLICATION_REHEARSAL", ROOT / "target/publication-rehearsal"))


class PublicationRehearsalTest(unittest.TestCase):
    def test_prepared_staged_and_public_consumers_and_false_promotion_control(self):
        reference = json.loads((REHEARSAL / "reference.json").read_text())
        self.assertEqual(reference["purpose"], "local-rehearsal-only")
        bundle = REHEARSAL / "bundle"
        manifest = json.loads((bundle / "manifest.json").read_text())
        for phase in ["staged", "published"]:
            with self.subTest(phase=phase):
                report = verify_remote(CANDIDATE, bundle, reference["bundleManifestSha256"],
                                       bundle / "evidence/public-key.asc", reference["primaryFingerprint"],
                                       REHEARSAL / phase, reference["preparations"][phase])
                self.assertEqual(report["status"], "fixture-passed")
                path = REHEARSAL / (phase + "-report.json")
                path.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
                with self.assertRaises(ValueError):
                    verify_remote_report(path, digest(path), manifest, report["deploymentId"], phase)


if __name__ == "__main__":
    unittest.main(verbosity=2)

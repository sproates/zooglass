# Coordinated release preparation

Prepare an unsigned service and embedded candidate from the same committed source
and version. This is the packaging foundation for [coordinated releases](../../docs/design/service-releases.md).
It does not sign, publish, tag or establish release qualification.

Use a clean committed checkout and the same JDK 25 for Java, javac, Javadoc and Maven.
From the repository root:

```sh
python3 zooglass/releases/prepare_candidate.py --version 0.1.4 \
  --seed "$HOME/.m2/repository" --output zooglass/target/coordinated-candidate
```

This explicit preparation makes two isolated clean builds, serially. Both use the
selected version and source commit, with the commit time as the Maven archive
timestamp. External cached dependencies seed isolated repositories; project artifacts
are excluded. Add `--offline` when the external cache is complete. Existing output
is never overwritten. A failed preparation leaves no completed candidate.

The output retains `first/` and `second/` in the existing embedded candidate format.
`combined/` contains `zooglass-<version>.jar` and a manifest binding its hash to the
source, toolchain, both embedded manifests, embedded payloads and runtime input.
Both complete service/runtime input hashes must match, in addition to the existing
embedded reproducibility and shared-class checks. The manifest marks the candidate
`unsigned-unqualified`; a successful build is not approval to release it.

Verify without rebuilding or downloading:

```sh
python3 zooglass/releases/candidate.py \
  --first zooglass/target/coordinated-candidate/first \
  --second zooglass/target/coordinated-candidate/second \
  --directory zooglass/target/coordinated-candidate/combined
python3 zooglass/releases/test_candidate.py
python3 zooglass/releases/test_prepared.py
```

Verification requires the same clean source checkout, as the embedded verifier
checks source/proof identity. Unit checks use explicit metadata fixtures; they do
not pretend those fixtures are executable service builds. The prepared-service test verifies the real distribution, starts it outside the
checkout, checks loopback health and stops it. Broader operational qualification
remains separate. CI reuses its existing two-clean-build budget for the combined
candidate and retains the embedded consumer, compatibility and signing checks.

## Existing build contracts

Ordinary service builds still use `0.1.0-SNAPSHOT` and produce `target/zooglass.jar`
and `target/zooglass-runtime.jar`. Coordinated preparation sets Maven `revision`
without editing tracked POMs and stamps the service's source commit in its manifest.
The embedded library is still extracted from those same runtime classes and checked
against the service. Historical embedded release preparation remains available.

Embedded 0.1.0–0.1.3 keep their original `embedded-v…` SCM tags. New release POMs
use `v<version>`; snapshots use `HEAD`. Combined preparation rejects historical
versions. Existing public release records are not rewritten.

The simulation host and projection-cost preparation still consume the development
snapshot. This slice does not add release-mode simulation-host preparation; that
would require matching its runtime dependency version explicitly. Installing that prepared development runtime with Maven `install-file` requires
explicit `-Dversion=0.1.0-SNAPSHOT`: this goal reads the supplied POM without
interpolating its `${revision}`. The existing CI projection-harness step supplies
that coordinate and consumes the same prepared runtime. Existing embedded
signing and public release-record validation keep their historical format. A combined
publication index and resumable publication workflow follow in the next increment.
Service example archives, notices, signatures, operational qualification and website
documentation remain required before any public release.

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
`distribution/` contains the versioned service ZIP, standalone JAR, distribution
manifest and canonical `SHA256SUMS`. The archive includes the exact prepared JAR,
Orders and SQLite Sales configurations/client, a startup guide, ZooGlass licence
and third-party texts with their inventory. `combined/` contains the versioned JAR
and a manifest binding its hash to the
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
python3 zooglass/releases/distribution.py verify \
  --candidate zooglass/target/coordinated-candidate \
  --output zooglass/target/coordinated-candidate/distribution
python3 zooglass/releases/test_candidate.py
python3 zooglass/releases/test_distribution.py
python3 zooglass/releases/test_prepared.py
```

Verification requires the same clean source checkout, as the embedded verifier
checks source/proof identity. Unit checks use explicit metadata fixtures; they do
not pretend those fixtures are executable service builds. The prepared-service test
verifies and extracts the real ZIP outside the checkout,
runs the bundled Orders and SQLite Sales clients against loopback processes, and
checks Sales recovery after a clean restart. It requires Node 26 for the client. Broader operational qualification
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
would require matching its runtime dependency version explicitly. Installing the
prepared development runtime with Maven `install-file` requires
explicit `-Dversion=0.1.0-SNAPSHOT`: this goal reads the supplied POM without
interpolating its `${revision}`. The existing CI projection-harness step supplies
that coordinate and consumes the same prepared runtime. Existing embedded
signing and public release-record validation keep their historical format. A combined
publication index and resumable publication workflow follow in the next increment.

## Checksums, signing and notices

The signature contract is a detached OpenPGP signature over the exact canonical
`SHA256SUMS` bytes, covering the standalone JAR, service ZIP and distribution manifest.
The manifest hashes the archive and its entries without a circular self-reference.
Signing and public-key verification will use the established release identity in the
publication increment; no signing credential is accessed during preparation or tests.
Checksums alone do not authenticate a publisher. Public promotion must require the
signature, both distributions' qualification and versioned documentation.

The notice collector inventories every nested runtime JAR and the root Boot loader.
Original text bytes and paths are preserved, including nested transitive notices.
Four missing-text dependencies have committed source-pinned supplements; loader
texts are bound to its exact classes. See `notices/supplements.json` for provenance.
Unknown missing texts, changed supplemental dependencies or changed loader bytes
block archive preparation. Dependency updates need a fresh notice audit. This is
text preservation and provenance, not an automated legal-compliance determination.

Full operational qualification, signatures and website documentation remain
required before any public release. Published predecessor compatibility is checked
by the local qualification command below.

## Qualify against a published predecessor

For the first combined 0.1.4 candidate, the required predecessor is published
embedded 0.1.3. Preparation reads its committed release record, downloads the exact
indexed compatibility archive once into a hash-addressed cache, verifies the archive
and baseline pins, and compiles the frozen consumer against the candidate. It does
not rebuild the service. The narrowly classified 0.1.2-to-0.1.3 API addition remains
separate from recognising published baseline identities.

```sh
python3 zooglass/releases/prepare_qualification.py \
  --candidate zooglass/target/coordinated-candidate \
  --output zooglass/target/published-compatibility \
  --reference zooglass/target/published-compatibility-reference.json \
  --baseline-cache zooglass/target/published-baselines
```

Retain the reference independently of the prepared evidence. Take its
`preparedManifestSha256` value for the next command:

```sh
python3 zooglass/releases/qualification.py \
  --candidate zooglass/target/coordinated-candidate \
  --prepared zooglass/target/published-compatibility \
  --prepared-sha256 YOUR_RETAINED_PREPARATION_HASH \
  --output zooglass/target/local-release-qualification
```

Qualification uses prepared artifacts only; it does not build or download. It checks
frozen binary and recompiled embedded consumers against the old SQLite store, then
runs the extracted Orders/Sales/restart examples and rejects invalid configuration,
an occupied port and an unusable SQLite destination. The last case uses a file where
a directory is required, not a platform-dependent permission-bit assertion.

The report binds the source, candidate/distribution hashes, published baseline,
compatibility preparation, toolchain and logs. Verification rechecks the prepared
consumer/API files, compiler identity and recorded compatibility results as well as
the report hash. Retain its printed SHA-256 separately.
Failure produces a failed report with the phase and retained logs; use a new output
path for another attempt. A cached baseline with the wrong hash is rejected rather
than silently replaced. No caller-supplied record or self-baseline can replace the
committed published predecessor. A later release version requires an explicit
predecessor-policy update; this first gate does not guess the next baseline.

A successful report has `releaseReady: false`. Protected deployment, PostgreSQL/HA,
remaining operational qualification, signatures, staged/public consumers, website
documentation and publication are still pending gates. This is local qualification,
not authority to publish. CI runs it once using the existing prepared build pair;
its separate self-baseline signing rehearsal remains clearly labelled fixture evidence.

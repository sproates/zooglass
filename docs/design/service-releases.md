# Independent service releases

Status: proposed implementation design, 9 December 2026. Independent service
releases and GitHub-hosted downloads are the agreed direction; this document does
not authorise publishing a particular release.

## Release identity and distribution

Publish the standalone service through GitHub Releases in `sproates/zooglass`.
The website links directly to version-specific release assets and release notes.
Users should be able to download, verify and start the service without Maven.

Use `service-v<version>` tags independently of `embedded-v<version>`. Propose
`0.1.0` as the first service version, consistent with the current service development
POM `0.1.0-SNAPSHOT`; confirm this when preparing the first candidate. The embedded
library remains on its own release sequence. Neither tag, release nor website
latest pointer advances the other product.

For the initial 0.x series, increment minor for intentional incompatible changes
and patch for compatible fixes or additions. Describe compatibility explicitly:
configuration, HTTP/WebSocket protocols, persisted data and operating requirements
are separate contracts. A version number alone is not migration guidance.

## Download contents

Each release supplies a versioned executable JAR, SHA-256 checksums, source tag,
release notes, and an archive containing runnable example configurations, start/stop
instructions and licence/third-party notices. Publish a machine-readable index
recording version, source commit, build prerequisites, artifact hashes and URLs.
Use the existing release signing identity where applicable; document verification
and distinguish signatures from checksums. Establish the exact signing/attestation
format in the packaging increment rather than implying it already exists.

The website's service version page includes the JAR download, checksum/signature
instructions, Java requirement, release notes and version-matched installation guide.
Use exact asset URLs rather than a mutable latest-download URL in numbered guides.
GitHub stores the builds; the website need not duplicate the JARs. Container images
are a later distribution option and do not block this first release.

## Build and qualification

Prepare a candidate from an exact reviewed commit with an explicit non-SNAPSHOT
service version. Check all references to the current service artifact/version before
changing packaging: embedded runtime-classifier consumption, timeline host builds,
Workbench preparation and CI must continue to work. A service release must not
accidentally change embedded Maven coordinates or publish a new library.

Build preparation is separate from tests. Tests consume the prepared candidate JAR,
never invoke Maven builds. Record toolchain and dependency inputs, scan packaged
contents for accidental test hooks/secrets, and verify two clean preparations for
reproducibility or document and resolve any unexplained difference before release.

Exercise the distributable outside the source checkout: verify checksums, start on
loopback, load bundled configurations, publish input, read and subscribe to views,
check health, terminate cleanly and restart against retained SQLite data. Include
invalid configuration, occupied port and unwritable storage failures with actionable
messages. Qualify protected access and PostgreSQL/HA using the existing applicable
checks for the profiles claimed by the release; a simple local smoke test does not
qualify all deployment modes. Check browser and adapter examples against the candidate.

Release notes state the tested platforms, Java requirements, configuration and
protocol compatibility, storage changes, migration steps and known limitations.
For the first release there is no previous official service binary to promise
upgrade compatibility with. Explain the treatment of existing development stores.
For later releases test supported upgrades against the previous released artifact;
state when downgrade requires restoring a backup rather than opening a newer store.

## Publication and recovery

Prepare a draft GitHub release and immutable candidate assets after review and
appropriate CI. Generate the matching documentation preview before promotion.
Obtain authorisation for the concrete first release and website publication; no
repeated permission is needed for routine preparation already within that scope.

On promotion, verify the tag's exact source commit, publish the prepared assets,
redownload them and check indexed hashes and the standalone smoke path. Publish the
matching documentation using the versioned documentation workflow. Only then advance
the service documentation latest pointer and mark release closeout complete.

Make the release script resumable with explicit prepared, uploaded, published,
verified and documented states. A retry checks existing tags and hashes before
reusing an asset; it never silently replaces published bytes. Website failure leaves
“artifact published; documentation pending” and the previous latest pointer intact.
A bad published artifact requires a corrected release, not overwriting its version.
GitHub has one repository-wide latest release. Preserve that alias for stable
embedded releases: their publication explicitly promotes the newest stable embedded
release, while service publication explicitly sets `make_latest=false`. Drafts,
prereleases and historical embedded backfills do not promote latest. Never rely on
GitHub's automatic latest selection. Existing released artifacts are unchanged.

Service tooling records the repository-wide latest tag before promotion and verifies
that service publication has not made its tag latest, including on resume after an
interrupted request. If the alias changes concurrently, accept only a verified newer
stable embedded release; otherwise stop closeout for reconciliation rather than
silently overwriting another release's metadata. Add fixture coverage for first
publication, retry, historical backfill and unexpected latest selection. Embedded
release tooling must adopt its explicit promotion policy as part of this increment.

Website download links always use exact versioned assets/tags or the product-specific
catalogue. Neither product's website latest pointer is derived from GitHub's global
alias; each advances only after its own release and documentation checks pass.

## Delivery

1. Audit build coupling; implement release version selection, packaging, manifest
   and focused tests without publishing a release.
2. Implement repeatable candidate qualification and resumable GitHub upload/promotion.
   Prepare the first candidate with evidence and independent review.
3. Complete its service manual and website download preview through the
   [documentation programme](versioned-website-documentation.md).
4. Publish the authorised release, verify public downloads, publish approved docs
   and record closeout. Preserve existing embedded releases and their versioning.

This sequence establishes the service release mechanism before the documentation
catalogue, while keeping the first public service release dependent on its manual.

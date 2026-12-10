# Coordinated ZooGlass releases

Status: proposed implementation design, 9 December 2026. Coordinated service/library
releases and GitHub-hosted service downloads are the agreed direction. This replaces
the earlier independent-release proposal; it does not authorise a particular release.

## Release identity and distribution

Publish one ZooGlass release with two distributions: a standalone executable JAR
on GitHub Releases in `sproates/zooglass`, and the embedded library on Maven Central.
Both use the same version and exact source commit. The website links to their
version-specific downloads and one documentation edition with two sections.

Use `v<version>` for new common release tags. Propose `0.1.4` as the first combined
release, subject to the compatibility assessment: a breaking change would require
a minor increment instead. Preserve `embedded-v0.1.0` through `embedded-v0.1.3`,
their artifacts and indexes as historical embedded-only releases. Do not create
service artifacts or claim service support for those historical versions.

Every new release publishes both distributions even if only one changed. Neither
has an independent release cadence or latest pointer. For the initial 0.x series,
increment minor for intentional incompatible changes and patch for compatible
fixes or additions. The strongest compatibility change in either distribution
determines the shared version. Describe configuration, HTTP/WebSocket protocols,
Java API/binary compatibility, persisted data and operating requirements separately;
a version number alone is not migration guidance.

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
version for both the service and embedded library. Check all references to the current service artifact/version before
changing packaging: embedded runtime-classifier consumption, timeline host builds,
Workbench preparation and CI must continue to work. Keep the embedded group/artifact identity `io.zooglass:zooglass-embedded`; only its
version advances. Audit existing release scripts, evidence indexes, tag references
and links that currently assume `embedded-v<version>` before adopting the common tag.
Both artifacts must identify the same source commit and selected release version.

Always verify both prepared artifacts, including an isolated embedded consumer and
its compatibility gate against the previous library release. Scope additional tests
to affected behaviour and supported interactions; an unchanged component still gets
artifact and consumer/startup checks. A shared version does not claim identical API
surfaces or supported profiles between service and embedded.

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

Prepare both immutable candidates, their signed manifests and a draft GitHub release
after review and appropriate CI. Generate the matching service/embedded documentation
preview from the same source and candidate Javadoc before promotion. Obtain
concrete release and website-publication authorisation. Routine preparation within
that scope needs no repeated permission.

Use one resumable release record keyed by version and source commit, with separate
states for Central staging/publication, GitHub assets/publication, verification of
both public distributions, numbered documentation deployment and latest promotion.
The record stores external operation IDs, hashes and evidence, not credentials.
Existing tags/assets/deployments are inspected before a retry; never silently replace
published bytes or upload the library again because another stage failed.

The publication sequence is:

1. Qualify both prepared candidates and the authenticated staged library consumer;
   prepare the GitHub draft with `make_latest=false` and all required assets.
2. Publish Central through the existing reviewed publisher. Verify the publicly
   downloaded library and Javadoc against the candidate and run its consumer checks.
3. Publish the exact GitHub release with `make_latest=false`; redownload the service
   and verify indexed hashes and standalone smoke checks. Verify the common tag's
   source commit and release index linking both distributions.
4. Publish and verify the approved numbered documentation, including hosted Javadoc,
   with the existing official latest pointers unchanged.
5. Once both public distributions and numbered docs pass, promote the website latest
   pointer, verify it, then explicitly promote the GitHub release with
   `make_latest=true`. Verify both pointers and record completed closeout.

Central, GitHub and the website cannot publish atomically. Central may advertise the
new library version before the combined release completes. Record this honestly as
partial publication; do not claim that Maven's own latest metadata follows our
completion gate. Official ZooGlass latest on the website and GitHub advances only
after the combined verification gate. The two pointer updates may temporarily differ;
resume the unfinished promotion rather than republishing artifacts. Capture previous
pointer values and stop for reconciliation if another release changes them, avoiding
an older retry moving latest backwards. Serialise release promotion operations.

If a registry or website stage fails, retain the preceding official latest and retry
only the incomplete operation. After one latest pointer has advanced, a failure in
the other leaves a verified release with incomplete promotion, not an unverified
artifact. Record that state and reconcile the pointers. A bad published artifact
requires a corrected shared release version, never overwriting the old version.
Historical backfills and prereleases never promote latest. Explicit promotion replaces
GitHub automatic latest selection, including in the former embedded-only workflow.

The immutable machine-readable release index joins both distributions' provenance,
qualified artifact hashes, documentation bundle identity and release notes. It is
prepared before publication; future public-verification report hashes and completion
state belong in the separate execution journal and closeout record. The index does
not hash itself or require rewriting after the public checks.

The exact documentation ZIP prepared and approved before release is also the asset
published on GitHub. Its candidate product metadata and preview plan describe the
content preparation state. They remain unchanged after publication. A separately
verified activation record will join that bundle hash to the public Central/GitHub
evidence, publication metadata and numbered website deployment. Only that verified
state may enable released/download labels or completion; a preview receipt alone
cannot do so. Record website deployment revision and final promotion evidence in
closeout. Website links use exact tagged assets and numbered documentation; the
single latest route is a deliberate convenience alias.

## Delivery

1. Audit build and release-tool coupling; implement common version selection,
   service packaging, shared manifest and focused tests without publishing.
2. Extend existing embedded qualification/publication with the service candidate
   and resumable combined release workflow. Independently review candidates/tooling.
3. Complete both manuals and the download preview through the
   [documentation programme](versioned-website-documentation.md).
4. Publish the authorised combined release, verify both public distributions and
   approved numbered docs, then promote latest and record closeout.

Test interrupted/ambiguous uploads, a publicly available library with failed service
publication, documentation failure, interruption between latest-pointer updates,
conflicting existing assets and stale retries after a newer release. These checks
use fixtures where publication would otherwise be irreversible; real release
qualification verifies the actual prepared and downloaded artifacts.

Release machinery precedes the documentation catalogue. The first public combined
release remains dependent on its manuals, so preparation does not require prematurely
publishing either distribution. Container images are not a prerequisite.

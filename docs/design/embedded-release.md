# Releasing the embedded JVM library

Status: accepted in PR #291 and delivered through PR #294. Embedded 0.1.0–0.1.2
have been published. This document retains the original release design; use the
[publication procedure](../../zooglass/embedded/publication.md) for current release operations.

The embedded runtime is qualified for ordinary Java applications, but adoption
still requires a local packaging step. We should make it possible to declare one
Maven dependency, read the API documentation and understand the consequences of
an upgrade. Distribution must preserve the evidence behind the existing library.
See the [usage guide](../../zooglass/embedded/README.md) and
[qualification report](../../zooglass/embedded/qualification.md).

## Distribution decision

Propose Maven Central as the primary distribution channel, with
`io.zooglass:zooglass-embedded:0.1.0` as the first public release. This retains the
local proof's coordinates and gives consumers normal Maven dependency resolution.
The version is a proposal, subject to namespace ownership and availability checks.
Do not silently substitute another group or overwrite an existing release.

A GitHub Release should accompany it under `embedded-v0.1.0`, linking the Central
coordinates, release notes, checksums and verification evidence. It is a record
and download convenience, not a second dependency repository. Keep service,
Workbench and embedded release versions independent; record their common source
commit rather than implying their support policies are interchangeable.

GitHub Packages would add repository/authentication setup for consumers. A manual
GitHub JAR download would retain local installation work. Neither should replace
Central unless namespace or publication readiness requires a revised decision.
Public snapshots are outside the first release; `0.1.0-SNAPSHOT` remains a local
development artifact until the next development version is selected.

Before external setup, confirm control of the `io.zooglass` namespace through the
Central Portal. Domain use is not proof of publisher access. Verify the project's
publisher account and consent to the service terms, signing identity, and recovery
arrangements. No new organisation or paid service is assumed. Sonatype describes
[namespace verification](https://central.sonatype.org/register/namespace/).

## What is supported

The initial 0.1.0 release established the Java 25 classpath profile: one trusted owner, static expanded
configuration, memory or exclusive local SQLite, ordinary and fact fields,
tracked/untracked sources, publication/progress/retirement controls and bounded
pull subscriptions. The existing supported-profile exclusions remain, including
PostgreSQL/HA, protected access, coalescing, dynamic views, callbacks and JPMS.
The accepted [registration extension](embedded-view-registration.md) adds bounded,
add-only view registration for the 0.1.3 candidate. It retains fixed sources and
the other profile limits. See the [candidate notes](../../zooglass/embedded/release-notes-0.1.3.md)
for its compatibility and recovery contract; candidate support is not publication.

The supported Java surface is the public types in `io.zooglass.embedded`, including
nested receipt values and documented exceptions. Public classes elsewhere in the
plain JAR remain implementation details even when Java permits imports. Generate
a machine-readable baseline of the supported signatures; fail if a supported
signature exposes an internal, Spring or Jackson type. Do not relocate or shade
the runtime to solve packaging, because that would discard existing class parity.

Support includes documented JSON configuration, input/control and snapshot
contracts used through this API. JSON field ordering, error message prose,
stack traces, internal packages and Java object serialisation are not contracts.
Document status/reason values, nullable fields and lifecycle failure behaviour.
Additional reason values require tolerant handling of unknown reasons; changes
to existing meanings require explicit compatibility assessment.

## Version and upgrade policy

Use `0.minor.patch` while the API is experimental. For a given minor line, patches
preserve supported Java source/binary compatibility and documented semantics.
Breaking changes require the next minor version and migration notes. A new minor
may break compatibility but must describe each break; pre-1.0 is not permission
for silent changes. No fixed maintenance period, response SLA or parallel support
for every old minor is promised. Prefer fixes on the current minor and explicitly
record any backport. A 1.0 stability promise is a later decision.

| Boundary | Release requirement |
| --- | --- |
| Java API | Compare signatures with the previous public release. Run an unchanged previously compiled consumer against the candidate, and compile its source against the candidate separately. Adding a record component or changing an exception/terminal contract is a compatibility decision, not an incidental refactor. Enum additions can break exhaustive source switches; additive does not automatically mean compatible. |
| JSON/configuration | Exercise retained fixtures and literal expectations. Preserve accepted configurations and existing meanings on patch releases; classify any corrected behaviour that changes an observable outcome. |
| Dependencies and JVM | Pin direct dependency versions and record resolved transitive bytes. Keep Java 25 and the audited dependency baseline explicit. A patch does not silently raise the Java baseline. Arbitrary application dependency overrides are not qualified. |
| SQLite | Create representative stores with the actual previous released binary, then qualify candidate opening before any retry, then verify identity, progress, facts/floors and continued writes. Document schema/configuration restrictions and refuse unsupported stores safely. |

A patch that cannot meet these conditions must be redesigned or released under the
next minor with migration guidance. Assess security fixes on the same basis;
urgency does not make an incompatible change compatible.

Storage compatibility is directional and separate from Java binary compatibility.
Never promise that an old binary can reopen a store written or migrated by a newer
one. Upgrade instructions require stopping the sole owner and making a consistent
backup with no active writer. Rollback means restoring that backup with the old
binary, losing subsequent writes unless the application can replay them safely.
Use the existing [SQLite contract](../../zooglass/docs/sqlite-storage.md), including
ownership and configuration validation; do not introduce a migration algorithm.

For the first release there is no previous public binary. Freeze its API inventory,
consumer binaries, input fixtures and representative SQLite stores as the future
baseline. Record their originating commit and hashes. Qualify the candidate against
that frozen baseline; describe this as a first-release self-baseline, not proof of
compatibility with an earlier public version. Retain fixtures/evidence as release
assets with a small committed manifest, not opaque database bundles in Git history.

## Candidate assembly

Keep one production implementation. An explicit preparation step builds the service
and classifier once from a clean, reviewed commit with pinned tools, then assembles
the plain library from the existing allowlist. Runtime tests consume prepared
outputs and never build or download on their own.

Extend the current packaging scripts rather than converting the repository into a
new multi-module build. Use one validated release version input for artifact names,
POM metadata, installation, examples and verification. Local proof mode stays
available. Eliminate duplicated snapshot filename assumptions; reject snapshots,
unresolved properties and inconsistent coordinates in release mode.

The candidate contains:

- The plain JAR with the existing MIT notice and approved production classes.
- A standalone POM with accurate name/description, project URL, licence, developer
  and SCM metadata, exact dependencies and no dependency on a private parent or
  local service/classifier install. Replace the obsolete packaging-proof wording.
- A sources JAR containing the exact source files for every included class family,
  from the same commit, with the licence. Include required implementation sources
  without exposing them as supported API. Reject test hooks and unrelated sources.
- A Javadoc JAR for the supported API, generated with resolved dependencies and
  checked links. Explain nullability, threading, ownership, bounded delivery,
  uncertain commit outcomes and recovery in the public API documentation.
- A manifest with coordinates, commit, toolchain versions, dependency inventory,
  SHA-256 hashes for every deliverable and both input service/classifier JARs,
  API baseline, test/evidence references and release notes.

Preserve byte equality between every plain-library production class and the
service/classifier from the same build. Check archive inventory, dependencies and
sources against the allowlist. Rebuild unsigned artifacts twice from the same
commit/toolchain in separate clean directories and compare JAR, POM, sources and
Javadoc bytes. Fix timestamps, entry ordering and path leakage where needed; do
not describe independent builds as reproducible until this check passes. Sign only
after unsigned verification; signatures are verified separately and are not
required to be byte-reproducible.

Central requires companion source/Javadoc artifacts, POM metadata, checksums and
PGP signatures. Generate its required checksum files as well as our SHA-256
manifest. Sign each publishable JAR and POM, verify every signature against the
recorded public-key fingerprint, and keep private keys and publisher tokens out of
Git, test outputs and downloadable evidence. Check the current
[publishing requirements](https://central.sonatype.org/publish/requirements/)
when implementing; pin the chosen publication tooling then.

## Verify once, promote the same candidate

Preparation freezes the unsigned payload and its manifest. Verification rejects
missing, extra, changed or inconsistent payload files. Signing creates a separate
final bundle containing those exact payload bytes, signatures and required
checksums; freeze a final manifest and bundle hash after verifying them. Bind
publication approval to that final hash and the specific deployment ID. Publishing
must not invoke a new build or resolve a newer snapshot. Any payload, signature,
source commit or policy change creates a new candidate and invalidates its approval.

1. Run the applicable main-branch CI gate and independent review on the candidate
   source commit. Preserve existing embedded, shared-runtime and packaging checks.
2. Resolve the candidate through a temporary Maven-layout repository using an
   isolated consumer repository with no local `io/zooglass` artifacts. Verify the
   resulting dependency inventory and run orders, progress and facts consumers.
   Compilation/resolution are explicit preparation steps; execution uses prepared
   classes. Include missing dependency, stale source/class, changed hash and
   accidental Boot/test-content negative controls.
3. Run the compatibility and clean-rebuild checks above. Review generated Javadoc
   and release notes, not just whether their files exist. Scan the bundle for
   credentials, absolute build paths and unsupported packaging claims.
4. After publisher readiness and explicit staging authorisation, sign and upload
   the exact candidate in user-managed/manual publication mode. Record the
   deployment ID, manifest hash and validation result. Verify downloaded staged
   artifacts and resolve an isolated consumer through that deployment's specific
   download URL, not the aggregate validated-deployments URL. Otherwise a different
   candidate could satisfy the same coordinates.
5. Present the candidate version, commit, hashes, profile, known limits and evidence
   for explicit publication approval. A PR merge, tag push or successful validation
   does not constitute that approval. Promote that deployment without rebuilding.
6. Resolve the published coordinate from Central in a new isolated repository,
   compare bytes/signatures and rerun the prepared consumer checks. Allow bounded
   propagation waits; report unavailability instead of repeatedly republishing.
   Only after this passes, publish the GitHub Release and adoption announcement.
   Website publication remains a separately approved change.

Use the Portal's [manual deployment lifecycle](https://central.sonatype.org/publish/publish-portal-api/).
The first release should be a documented maintainer-run command sequence, with no
publish-on-push/tag workflow. Non-publishing qualification may run in CI without
release credentials. Keep credentials available only for explicit signing, upload, authenticated staged
verification, deployment status/drop and promotion commands. Never persist them in
the candidate directory or consumer settings retained as evidence.

If upload times out, query the recorded deployment before retrying. If no deployment
ID was returned, reconcile through the Portal/deployment listing using a unique
candidate name and identity; stop for manual reconciliation if the result remains
ambiguous. Never blindly upload again. Drop a failed
unpublished deployment rather than promoting it. After publication, versions are
[immutable](https://central.sonatype.org/faq/can-i-change-a-component/): withdraw the
recommendation and issue corrected notes/new coordinates with a new version. Never
attempt replacement bytes at the same version. If post-publication verification
fails, stop announcement and report the exact failure; successful upload is not
release acceptance. Retain the candidate and deployment evidence for diagnosis.

## Delivery and acceptance

This is one design PR followed by three proposed implementation slices. Each slice
needs its own review and merge acceptance. External publisher readiness may block
the last slice without blocking local packaging and compatibility work.

| Slice | Deliverable and completion condition |
| --- | --- |
| 1. Release candidate packaging | Version-aware assembly, corrected POM, matching sources, API Javadoc, manifest and deterministic unsigned packaging. All existing consumers still pass; wrong versions/inventory and non-reproducible candidates fail. No upload. |
| 2. Compatibility and consumer qualification | API/JSON/dependency/storage policy checks, frozen first-release baseline, isolated candidate resolution and negative controls. Repeatable commands produce a reviewable evidence report; tests consume prepared artifacts. No upload. |
| 3. Maintainer release procedure | Signing, manual staging/promotion commands with no rebuild, deployment recovery and downloaded-byte/consumer checks; readiness checklist and release notes. Exercise commands against local/fake responses before separately authorised real staging and publication. |

The programme finishes only when the explicitly approved version is available from
Central and its independently resolved consumer passes, with evidence and support
limits published. A finished release tool alone is not a released library. If
publisher readiness or approval is unavailable, report the tooling as complete and
the release as pending; do not expand scope to a substitute channel automatically.

Open readiness items: verified namespace access and coordinate availability;
publisher account and terms; signing key custody/recovery and published fingerprint;
release version/tag availability; a dated dependency/security review and any
unresolved findings. These must be resolved before the release candidate is
approved. No credentials, accounts, namespace registration or public publication
are created by accepting this design.

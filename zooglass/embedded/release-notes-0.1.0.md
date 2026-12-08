# ZooGlass embedded 0.1.0

Published to Maven Central as `io.zooglass:zooglass-embedded:0.1.0`. The
[GitHub release](https://github.com/sproates/zooglass/releases/tag/embedded-v0.1.0) records the source commit, signed bundle
and manifest hashes, deployment ID, signing fingerprint and verification evidence.
The release uses source commit `5ca59abfc7fcdf526a12cb38f3e52994c79b402c`.

The [evidence index](releases/0.1.0.json) pins every retained asset by SHA-256.

These notes describe the completed release. The signed bundle retains its original
pre-publication notes unchanged.

The library provides ZooGlass reconciliation inside an ordinary Java 25 application.
It supports a single trusted owner, static expanded configuration, memory or exclusive
local SQLite storage, ordinary and fact fields, tracked and untracked sources,
publication/progress/retirement controls and bounded pull subscriptions.

The supported API is `io.zooglass.embedded`. Other classes in the plain JAR are
implementation details. PostgreSQL/HA, protected access, coalescing, dynamic views,
callbacks, JPMS and arbitrary dependency overrides are not qualified for this release.

There is no earlier public embedded version. Compatibility evidence is a first-release
self-baseline; it does not demonstrate an upgrade from a historical release. Future
patches preserve the documented Java/JSON and directional storage contracts within
this minor line. Breaking changes require a new minor and migration notes.

For SQLite upgrades, stop the sole owner and take a consistent backup. Reopening
newer stores with older binaries is not promised. Rollback restores the backup and
may lose subsequent writes. No support SLA or fixed maintenance period is offered.

Consumers can resolve `io.zooglass:zooglass-embedded:0.1.0` directly from Maven Central.
See the [usage guide](README.md), [qualification](qualification.md),
[compatibility procedure](compatibility.md) and [release policy](../../docs/design/embedded-release.md).

## Publication qualification

The owner approved publication of deployment
`71455cfd-d9c2-4b79-a463-73d167622641` using an alternate staged check after the
token-authenticated Publisher API returned HTTP 403. All 24 files downloaded from
the validated deployment through the Portal matched the signed bundle byte for byte.
An isolated local replay of those downloaded files passed Maven resolution and ten
consumer checks. Its report remains `fixture-passed`; it does not claim successful
token-authenticated API access.

After publication, direct unauthenticated downloads from public Maven Central,
byte comparison, isolated Maven resolution and consumer checks passed. The release
evidence retains both the staging exception and the public verification result.

## Dependency review

Jackson core and databind are pinned to 3.1.7, including the service and runnable
consumers. This patch addresses the seven advisories matched against 3.1.5 during
the 8 December 2026 pre-release review. OSV returned no matching advisories for
3.1.7 on that date; this is not a guarantee that no vulnerabilities exist.
See the [Jackson core](https://github.com/FasterXML/jackson-core/releases/tag/jackson-core-3.1.7)
and [databind](https://github.com/FasterXML/jackson-databind/releases/tag/jackson-databind-3.1.7)
patch notes. Release qualification must use freshly prepared dependency evidence.

The shipped Javadoc opens with an embedded-runtime introduction, dependency setup
and a complete order-summary example, followed by API contracts and links to the
full integration guides.

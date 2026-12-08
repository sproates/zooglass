# ZooGlass embedded 0.1.0: proposed first release

Status: release preparation only. No Central publication or release date is claimed.
Before approval, attach the exact commit, signed bundle/manifest hashes, deployment
ID, signing fingerprint, security review and staged-consumer report to the release record.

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

After publication is verified, consumers can use
`io.zooglass:zooglass-embedded:0.1.0`. Until then, use the documented local preparation.
See the [usage guide](README.md), [qualification](qualification.md),
[compatibility procedure](compatibility.md) and [release policy](../../docs/design/embedded-release.md).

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

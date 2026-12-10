# Use ZooGlass embedded 0.1.2

Maintain live views inside your Java application. Your application supplies
publications and owns the runtime, local storage and reader threads. This edition
publishes the embedded library only; it has no corresponding service distribution.

This documentation patch has a binary JAR identical to 0.1.1; its runtime behaviour and API are unchanged.

These guides were written retrospectively and checked against this published version.

## Prepare the dependency

Use Java 25, Maven and the ordinary classpath. Add this dependency inside your
application POM's `dependencies` element:

```xml
<dependency>
  <groupId>io.zooglass</groupId>
  <artifactId>zooglass-embedded</artifactId>
  <version>0.1.2</version>
</dependency>
```

Maven resolves the JSON, logging API and SQLite driver dependencies. The supported
application API is `io.zooglass.embedded`; other shipped classes are implementation
details. A host logging provider is optional. Arbitrary dependency overrides and
JPMS deployment are not qualified by this release.

The immutable Javadoc setup example names 0.1.1. Use the 0.1.2 dependency above for this edition.

Continue with the complete [order tutorial](../common/tutorial.md), including
memory execution and separate-process SQLite recovery. The same Java example uses
only APIs available in every historical edition; its resolved dependency remains
0.1.2. For receipt and shutdown decisions, read [runtime ownership](../common/lifecycle.md).

## Supported scope

Declare views at startup; this version has no runtime view-registration API.

Memory and exclusive local SQLite support ordinary fields, retained facts, progress,
freshness and bounded pull subscriptions. Read the [configuration profile](../common/configuration-profiles.md)
before reusing a configuration from another deployment. These releases do not supply
protected listeners, PostgreSQL/HA, callbacks or coalescing delivery.

Use this edition's API tab for its original Javadoc. Historical Javadoc repository
links may follow `main`; use these versioned guides and pinned source references
for this edition's behaviour. Upgrades are directional: retain a stopped SQLite
backup and old binary for rollback; do not assume an older binary can reopen newer state.

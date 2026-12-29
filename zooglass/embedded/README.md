# Embedded JVM runtime

Run ZooGlass inside a Java 25 application with the same reconciliation and storage
implementation as the standalone service. The API provides `open`, `publish`,
`snapshot`, `advanceProgress`, `retireFacts`, `registerView`, bounded pull subscriptions and `close`. Start with the [integration recipe](integration-guide.md) to choose configuration
and checkpoint handling, then run the
[orders and payments walkthrough](../../examples/embedded-orders/README.md) against Maven Central. Read
the [qualification report](qualification.md) for evidence and limits.
The [progress walkthrough](../../examples/embedded-progress/README.md) adds source
watermarks, gap confirmation and separate-process SQLite recovery.
[Version 0.1.6](https://github.com/sproates/zooglass/releases/tag/v0.1.6) is published to Maven Central
as `io.zooglass:zooglass-embedded:0.1.6`, alongside the standalone service from the
same source revision. The [versioned Java guide](https://zooglass.io/documentation/0.1.6/embedded/)
and [release notes](https://github.com/sproates/zooglass/releases/tag/v0.1.6) describe this release.
The [release Javadoc](https://zooglass.io/documentation/0.1.6/embedded/api/io/zooglass/embedded/package-summary.html)
includes a package introduction, Maven setup and a complete orders-and-payments
program in `io.zooglass.embedded`. Repository guides follow main; the numbered
guides and Javadoc describe their release. The [Javadoc JAR](https://repo.maven.apache.org/maven2/io/zooglass/zooglass-embedded/0.1.6/zooglass-embedded-0.1.6-javadoc.jar)
is also available for offline use.

Version 0.1.3 introduced [dynamic view registration](integration-guide.md#register-a-view-after-startup)
over existing configured sources. The [registration walkthrough](../../examples/embedded-registration/README.md)
shows how to retain desired configuration and recover an interrupted addition.
The [qualification record](registration-qualification.md) covers concurrency, recovery and compatibility.

The development library also offers [durable view output](durable-output.md)
for one SQLite view. This addition is unreleased and requires a new file.
The [fulfilment example](../../examples/embedded-fulfilment/README.md)
shows how a returning worker processes a reservation that has already been withdrawn.

## Use the API

Only `io.zooglass.embedded` is the supported application namespace. Its signatures
use JDK types and immutable values; internal runtime classes are not API.

```java
try (var runtime = EmbeddedRuntime.open(configurationJson, EmbeddedOptions.memory(8))) {
    PublicationReceipt receipt = runtime.publish(publicationJson);
    Optional<EmbeddedSnapshot> snapshot = runtime.snapshot("summary", "order-1");
}
```

Use `EmbeddedOptions.sqlite(Path.of("views.sqlite"), 8)` for an exclusively owned
local database. The configuration's `storage` must match. The integer reserves
an explicit active subscription allowance (1–1,024). No application connection,
executor or transaction is accepted.

Configuration is expanded contract-version-2 JSON with static views, untracked or contiguous-sequence
sources, ordinary fields and retained fact collections/sums. Existing mapping, required contributions, priority,
history and receipt-age strategies work through the shared runtime. Delivery must
be `disconnectOnOverflow`, with 2–65,536 queued messages and 1–67,108,864 bytes.
Profile validation finishes before timers or storage open. Coalescing, protected stores and PostgreSQL/HA are outside this profile.
See the [configuration guide](../docs/configuration.md) for shared policies.

## Declare source progress

Use contiguous tracking only when each original source entity has its own contiguous
publication sequence. A feed-wide offset shared by several entities does not qualify.
Configure `progress.mode: contiguousSequence` and its start/range bounds as described
in the [source progress guide](../docs/source-progress.md).

```java
ProgressReceipt result = runtime.advanceProgress("""
    {"sourceId":"fleet","epoch":"trip-1","sourceEntityId":"car-1","throughSequence":42}
    """);
```

This promises no new publications through 42 for that source, epoch and entity.
It confirms gaps without filling them. Inspect `status.inputs` in snapshots for
missing ranges, `completeThrough` and promise violations. Sequence completeness
and required-field readiness are different: neither means business completion.

The receipt preserves the service's watermark fields and reasons. Memory reports
`applied`; SQLite reports `committed`. Retrying the latest equal boundary returns
`duplicate`, its original version and no changed views. A lower boundary is rejected;
historical control receipts are not retained. Controls consume no data sequence
and do not move its identity floor. They can create a stream within `maxStreams`.

Malformed text, including null, returns `rejected/invalidProgress` with null identity,
boundary and version. A valid boundary below the configured start is also
`invalidProgress` but retains identity, boundary and the current version. Normal
rejections leave the runtime usable. Processing failures throw
`RuntimeUnavailableException`, close admission and terminate subscriptions. The
outcome may have committed: reopen and retry the same boundary before advancing.

Progress-only status changes reach existing pull subscriptions and use their usual
queue limits. Valid controls perform due freshness expiry first, including retries
and rejections; their changed-view list describes the control itself. Watermarks
do not refresh receipt age. Malformed controls never reach reconciliation.

SQLite reopen retains progress and the latest control's version. Existing source
contracts are immutable: enabling tracking on a previously untracked source is not
an automatic database migration. No extra thread or application transaction is added.

## Correct and retire facts

Configure `activeFacts` or `sumActiveFacts` fields and publish their create, revise
and retract envelopes through `publish`. The [fact guide](../docs/fact-collections.md)
explains birth sequences, revisions, exact totals and capacity. Each field has one
source; both tracked and untracked sources are supported. Retractions retain
counted tombstones. To reclaim capacity, retire old births explicitly:

```java
FactRetirementReceipt result = runtime.retireFacts("""
    {"viewId":"match","entityId":"game","fields":["goals","score"],"minimumBirthSequence":41}
    """);
```

This removes births below 41 from the named fields together, including active facts
and tombstones, and recalculates their projections. Use the canonical view entity ID;
named fields must share a source and mapping. Retirement does not update other views.
Inspect every publication target: a correction can update a latest-revision field
while a first-fact target rejects it. Whole-publication failures such as unknown
facts or capacity exhaustion consume no identity and can be retried once resolved.

An advancing retirement reports `applied` or `committed`, a null reason, resulting
floors and a new version. Equal floors report `unchanged` at the current runtime
version, not a retained original version. Lower floors reject the whole control.
Malformed input, including null, returns `invalidFactRetirement` with null control
and version. Parsed rejections retain the canonical control and current version.
Both rejection forms have empty floors and changed-view collections. Returned maps,
lists and nested control fields are immutable.

Retirement never refreshes receipt age or advances source progress. Due freshness
expiry runs before a valid control, even if it is unchanged or rejected. Fact/status
changes use the normal bounded subscriptions. A storage/processing failure throws
`RuntimeUnavailableException` and terminates handles; the outcome may have committed.
Close/reopen and retry the same control, accepting its current-state `unchanged`
result. An older control can become backwards after a later floor advance.

Fact-enabled SQLite uses the existing schema/recovery rules. Retained duplicate
publications keep their original receipts without restoring retired facts. This
API was delivered in PR #288. Recovery/interactions, including four embedded
process-death cases, are recorded in the [qualification report](qualification.md);
that slice was delivered in PR #289. Follow the
[fact walkthrough](../../examples/embedded-facts/README.md) for a runnable Java
application, separate-process recovery and capacity reclamation. Its final consumer
and service-parity qualification was delivered in PR #290.

## Consume live snapshots

Each subscription follows one exact view/entity. It starts with the current public
snapshot, then receives subsequent changes in FIFO order. Baseline and listener
registration are atomic, so an update cannot fall between them.

```java
try (var subscription = runtime.subscribe("summary", "order-1")) {
    Optional<EmbeddedSnapshot> next = subscription.next(Duration.ofSeconds(5));
    // Empty means timeout. Process a returned snapshot on your own thread.
}
```

`next(Duration.ZERO)` polls. Positive durations wait against monotonic elapsed
time. Negative durations and values too large to represent in nanoseconds are
rejected. One thread may call `next` at a time; a second concurrent reader fails
immediately with `IllegalStateException`. Interruption throws `InterruptedException`
and leaves the subscription usable. The runtime creates no consumer threads and
runs no application callback under its state lock.

Each queue is bounded by the configured message count and encoded UTF-8 bytes.
An oversized baseline fails opening without retaining a listener or consuming an
active slot. Unknown views raise `IllegalArgumentException`; reaching the active
subscription limit raises `IllegalStateException`. A baseline projection failure
raises `SnapshotProjectionException` without failing the runtime. Closing a handle
releases its slot, and a failed handle also releases it automatically.

A terminal handle discards queued snapshots and wakes waiting readers.
`SubscriptionClosedException.reason()` reports the first reason, unchanged by
later failures or repeated closure:

| Reason               | Meaning                                                                  |
| -------------------- | ------------------------------------------------------------------------ |
| `CLOSED`             | The application closed this handle.                                      |
| `RUNTIME_CLOSED`     | Runtime shutdown terminated the handle.                                  |
| `RUNTIME_FAILED`     | Processing or autonomous freshness failed. Close and reopen the runtime. |
| `OVERFLOW`           | The pending queue exceeded its count or byte budget.                     |
| `SNAPSHOT_TOO_LARGE` | One encoded snapshot exceeded the byte budget.                           |
| `PROJECTION_FAILED`  | An update could not be projected or encoded.                             |

After a local queue or projection failure, open a new handle for current state.
This is a live state feed, not durable event replay. A snapshot already dequeued
may still be processed after close; no later snapshot can be claimed. Queue limits
do not bound retained runtime state or snapshots held by application code.

## Outcomes and ownership

Use the [receipt decision guide](integration-guide.md#decide-whether-to-acknowledge)
before connecting `publish` to an upstream acknowledgement or checkpoint.

`publish` returns the existing receipt meaning: memory reports `applied`, SQLite
reports `committed`, and retries retain the original version and target outcomes.
An overall commit can include rejected targets or fields: inspect `targets`,
including nullable entity IDs and historical target/field details. A malformed
publication returns `rejected` / `invalidEnvelope`. Well-formed fact metadata follows
the shared source/epoch checks before `factsNotConfigured`.

Snapshots contain the full public JSON envelope, preserving exact numbers without
exposing mutable JSON trees. Unknown views return `Optional.empty()`; a known view
without input returns its version-zero baseline. Returned receipts and snapshots
remain detached from subsequent publications and shutdown.

One owner serialises publication, reads, freshness and closure. All callers are
trusted, so the host application supplies its own authentication and admission
limits. Embedding does not share a transaction with your application's database,
create clustering, or make wall-clock execution deterministic.

- Invalid configuration raises `EmbeddedConfigurationException` with a sanitised
  code, path and reason. Unsupported profile settings acquire no store.
- Processing or background freshness failure makes the handle unavailable.
  `RuntimeUnavailableException` retains the cause; a publication may have committed.
  Close, reopen and retry the same identity and bytes to recover safely.
- A projection-only read failure raises `SnapshotProjectionException` without
  treating a healthy store as failed.
- Closing rejects new calls with `RuntimeClosedException`, attempts all owned
  cleanup and waits up to five seconds for the timer worker outside the state lock.
  Interrupt status is restored. Cleanup failure raises `RuntimeCloseException`;
  repeated closes report the same cleanup result.

Use try-with-resources. The library installs no shutdown hook or network listener.
SQLite has exclusive process ownership and rejects protected stores. Use a local
filesystem with suitable locking, and follow the [recovery contract](../docs/sqlite-storage.md)
for compatible configuration, downtime expiry and clock rollback.

## Prepare and verify

This is the contributor workflow for unpublished library changes. Application
users can [use the published release](integration-guide.md#start-with-the-released-library)
without building ZooGlass.

Run from `zooglass/` with JDK 25 and Python 3.9 or later. If the current service
and runtime classifier have already been packaged, skip the first command.

```sh
./mvnw --batch-mode clean package -DskipTests
python3 embedded/prepare.py
python3 embedded/verify.py
```

[Preparation](prepare.py) reads `target/zooglass.jar` and
`target/zooglass-runtime.jar`. It writes the plain JAR and its independent
[consumer metadata](pom.xml) to `embedded/target/proof/`. Use the script to
assemble the JAR. The POM describes the artifact and has no sources to compile.

Preparation installs the artifact into a temporary Maven repository, resolves
the [probe](consumer/pom.xml), [orders application](../../examples/embedded-orders/pom.xml),
[progress application](../../examples/embedded-progress/pom.xml)
and [fact application](../../examples/embedded-facts/pom.xml) there, and compiles
only their Java sources. All dependency inventories must match
the audited libraries. Source and prepared-class hashes detect stale examples.
Maven can download external dependencies. To reuse a populated cache offline,
run the following in place of the preparation command. The temporary copy
excludes `io/zooglass` and is removed after preparation.

```sh
MAVEN_ARGS=--offline python3 embedded/prepare.py --seed "$HOME/.m2/repository"
```

[Verification](verify.py) runs against prepared artifacts. It never invokes
Maven or a compiler. Repeat preparation after changing either input JAR, the
allowlist, the POMs, the probe or application inputs/sources. Rebuild the service
first if its sources changed. Verification also runs the order/payment walkthrough
against a fresh SQLite path and confirms that a second run refuses that path
without changing the database. It runs the progress application in separate create
and reopen JVMs, verifies recovered state before retries, refuses missing recovery
state and confirms that repeated creation cannot modify the database.

For release work, the [unsigned candidate guide](release.md) describes two clean
builds, matching sources/Javadoc and provenance checks. This is separate from
local proof preparation and does not publish a version.

## Use the artifact in your application

Declare the dependency in your application. Maven resolves it from Central
without a local installation or additional repository:

```xml
<dependency>
  <groupId>io.zooglass</groupId>
  <artifactId>zooglass-embedded</artifactId>
  <version>0.1.6</version>
</dependency>
```

Run on Java 25. SQLite uses native code; the prepared example uses
`--enable-native-access=ALL-UNNAMED`. Choose your own SLF4J provider if you need
logging. The supported API is experimental while ZooGlass is pre-1.0; requalify
when changing the JVM or dependencies. The
[release policy](../../docs/design/embedded-release.md) defines compatibility and
upgrade limits.

For local development, prepare and install the snapshot from `zooglass/`:

```sh
./mvnw --batch-mode org.apache.maven.plugins:maven-install-plugin:3.1.4:install-file \
  -Dfile=embedded/target/proof/zooglass-embedded-0.1.0-SNAPSHOT.jar \
  -DpomFile=embedded/pom.xml
```

Use `0.1.0-SNAPSHOT` in your application only when testing that local build.

Embedding suits a trusted application that owns its runtime lifecycle and store.
Use the separate service when you need independent deployment, process isolation,
protected viewer access or the existing PostgreSQL HA profile. Multiple embedded
instances do not share state, and application transactions do not include a
ZooGlass commit. Embedding is not itself deterministic timeline execution.

## What the proof checks

- [The allowlist](classes.txt) names top-level classes relative to
  `io.zooglass`. Each entry includes its nested classes. [Archive checks](artifact.py)
  compare their bytes with both production JARs. The only other entry allowed
  is the repository's [MIT notice](../../LICENSE).
- The consumer declares only `io.zooglass:zooglass-embedded`. Its resolved
  external JARs must match the service's Jackson annotations, core and databind,
  SLF4J API and SQLite JDBC byte for byte. An SLF4J warning about a missing
  provider is expected because the proof supplies no logging backend.
- `jdeps` checks class references with just those five external JARs available.
  The ordinary application probe imports only the public embedded API. It applies
  in memory, commits in a separate JVM, then reopens SQLite in another JVM to check
  duplicate recognition and the recovered projection.
- Negative tests remove a referenced class, alter a production class, add Boot
  auto-configuration metadata and introduce an extra consumer dependency.

The shared coordinator still references internal classes for other modes,
including PostgreSQL and HA. Their presence conveys no support for those modes.
The proof includes no PostgreSQL driver, service launcher, web server or
simulation host. Review changes to the allowlist and dependency inventory
together with the packaging checks before widening this boundary.

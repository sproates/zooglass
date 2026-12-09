# Embedding ZooGlass in an existing JVM service

Status: accepted in PR #279, 6 December 2026. PR #280 delivered packaging.
PR #281 delivered publish/read and owned memory/SQLite lifecycle; PR #282 delivered
bounded pull subscriptions. The final [application walkthrough](../../examples/embedded-orders/README.md)
and [qualification report](../../zooglass/embedded/qualification.md) were delivered in PR #283.
Public package release is separate work.

[Embedded progress controls](embedded-progress-controls.md) extends this initial
profile. The API was delivered in PR #285 and its final consumer qualification in PR #286. The initial-profile exclusions below describe the original scope.

A [dynamic view registration proposal](embedded-view-registration.md) describes
adding view definitions through the embedded API. It is not yet implemented.

## Why provide a library?

An application may need ZooGlass's reconciliation and live views without operating
another server. It should be able to start the runtime, publish inputs, read the
result and stop it using ordinary Java calls. The standalone service remains useful
when deployment, access control or ownership needs to be independent of the app.

Both forms must run the same reconciliation implementation. Embedding changes who
owns the runtime, not what an accepted publication means. It also moves failures,
resource use and upgrades into the application's process. A shared process does
not make the app's database transaction atomic with a ZooGlass commit.

This proposal starts with one trusted application owner and a deliberately finite
profile. It provides a supported API rather than exposing `ViewCoordinator` as a
public compatibility commitment.

## First supported profile

| Concern | Initial contract |
| --- | --- |
| JVM | Java 25, matching the existing project baseline. Ordinary classpath use; no JPMS promise. |
| Deployment | One runtime owner per instance/store. Multiple independent instances may use separate stores. |
| Configuration | Expanded contract-version-2 JSON, validated before opening resources. Static sources and views. |
| Reconciliation | Existing untracked-source, non-fact policies admitted by the shared configuration validator, including entity mapping, required contributions, conflict selection, history and receipt-age freshness. |
| Storage | Memory or exclusive local SQLite. No supplied JDBC connection or application transaction. |
| Reads | Public projected snapshots, including provenance, status and publication sequences. |
| Subscriptions | One exact view/entity per handle; bounded FIFO; `disconnectOnOverflow`; fresh snapshot on each new handle. |
| Trust | All in-process callers are trusted operators. No HTTP authentication, viewer grants or tenant impersonation API. |

Reject tracked progress, fact fields, coalescing delivery, PostgreSQL/HA and unknown
settings before opening a store. These are explicit API-profile exclusions, not
removals from the standalone runtime. A well-formed fact-bearing publication uses
the existing admission order, including unknown-source/epoch checks and the
`factsNotConfigured` rejection with identity/version retained. Only malformed fact
metadata is an invalid envelope. There is no dynamic view registration, progress
or retirement API in the first release. Supporting those later requires their
matching controls and acceptance tests, not silent partial support.

The library opens a new private SQLite store or a compatible unprotected store
under the existing recovery rules. It must refuse a protected/tenant-bound store;
embedding is not a route around its ownership check. SQLite files belong on a local
filesystem with the required locking semantics, not shared network storage.
Application replicas have independent state even with identical configuration;
they cannot share a SQLite path. The host application owns authentication,
caller admission and request limits. Use the
[SQLite recovery contract](../../zooglass/docs/sqlite-storage.md) for configuration
compatibility, downtime and clock-rollback treatment. Recovery and freshness
reconciliation finish before the first snapshot or subscription baseline.

## Application API

The supported namespace is `io.zooglass.embedded`. Its public signatures use only
JDK types and immutable library values. They expose no Spring, Jackson, JDBC,
coordinator, clock, executor or storage implementation objects.

```java
// Implemented API; see the embedded guide for preparation and consumption.
EmbeddedRuntime.open(String configurationJson, EmbeddedOptions options);

PublicationReceipt runtime.publish(String publicationJson);
Optional<EmbeddedSnapshot> runtime.snapshot(String viewId, String entityId);
EmbeddedSubscription runtime.subscribe(String viewId, String entityId);
void runtime.close(); // EmbeddedRuntime implements AutoCloseable

Optional<EmbeddedSnapshot> subscription.next(Duration timeout) throws InterruptedException;
void subscription.close(); // EmbeddedSubscription implements AutoCloseable
```

`EmbeddedOptions.memory(maxSubscriptions)` and
`EmbeddedOptions.sqlite(path, maxSubscriptions)` make storage ownership and the
subscription count limit explicit. The option must match configuration storage.
Accept 1–1,024 active subscriptions. Per-subscription limits come from existing
`delivery` settings: 2–65,536 queued snapshots and 1–67,108,864 UTF-8 bytes for this
profile. Existing defaults remain 128 snapshots and 1,048,576 bytes per queue.
These are validation caps, not recommended allocations or capacity claims. Reject
out-of-profile values before opening resources; there is no unbounded default.

Configuration is the existing expanded format. Callers can use the existing
configuration authoring tools before startup; the library does not introduce a
second builder grammar or DSL. The complete document and embedded profile are
validated before starting timers or acquiring a store. Failures report a useful
path/reason using the existing `ConfigurationInspection` diagnostics without
echoing secrets, publication payloads or raw parser causes.

Publication text goes through the shared strict parser, preserving exact numbers,
duplicate-key rejection, sequence bounds and Unicode checks. A direct constructor
for the current internal `Publication` would bypass part of that validation.
Invalid publication envelopes return the existing rejected/invalidEnvelope receipt;
configuration and invalid API arguments throw distinct validation exceptions.

`PublicationReceipt` retains status, reason, nullable stream/sequence/version,
changed views and every target/field outcome. It distinguishes historical `targets: null` and `fields: null` from empty lists. Nested values and collections are immutable.
A duplicate returns the retained original receipt version and target details,
with no newly changed views. Preserve all status levels verbatim: a top-level applied/committed receipt can
contain rejected targets, and an accepted target can contain rejected fields if
another field succeeded. The caller decides whether its required contributions
were accepted.

`EmbeddedSnapshot` contains view/entity/version and immutable JSON text for the
complete existing public snapshot envelope. That keeps arbitrary payload numbers
and fields intact without making Jackson part of the application API. It contains
public projected values, never retained internal contribution envelopes. Unknown
views return an empty optional for snapshot reads and fail subscription opening;
a known view's empty version-zero baseline remains a real snapshot. The application
can parse JSON with its own library. Convenience typed payload binding is deferred.

A publication receipt describes processing. `applied` in memory does not promise
durability; `committed` in SQLite follows the existing commit-before-install rule.
Neither means a subscriber has consumed a snapshot. A processing/infrastructure failure throws a typed
`RuntimeUnavailableException`, rather than synthesising the service transport's
failed/processingFailure receipt. Its publication outcome is unknown: the failure
may occur after a durable commit, so it is not a safe instruction to advance the
source checkpoint. Retain identity and bytes, close/reopen after storage failure,
and retry under the existing duplicate and identity-window rules. A timeout or
thread interruption does not undo a publication already admitted.

## Pull subscriptions keep application code outside reconciliation

A caller owns the thread that invokes `next`. There are no application callbacks,
worker executors or library-created delivery threads in this first API. That avoids
running unknown application code under the coordinator lock and makes a stalled
consumer a queue problem with an explicit limit.

Opening a subscription is one operation under the coordinator monitor: validate
the view and limits, obtain the current public snapshot, encode and size it, queue
that baseline, then attach the listener before releasing the monitor. Snapshot
reads can expire stale values, so obtain the baseline before attaching this new
listener. Existing subscribers continue to receive those freshness changes.
No update may fall between the baseline and registration, and the baseline must
be the first delivered item. Failed opening leaves no listener or handle behind.

The listener performs only projection, encoding and nonblocking queue admission
of immutable snapshots. It does not call application code or wait for the consumer.
Catch projection/encoding failure at this boundary and terminate the affected
subscription; the current coordinator notification loop isolates listener exceptions.
Do not mistake that isolation for successful delivery.

`next(Duration.ZERO)` polls. A positive finite duration waits at most that long
using monotonic elapsed time, including spurious wakeups. Timeout returns empty;
terminal state throws `SubscriptionClosedException` with a stable reason. Negative
or unrepresentable durations are rejected. Only one concurrent reader is allowed
per handle; a second fails immediately. Interruption throws `InterruptedException`
and leaves the handle usable.

Overflow, an oversized update, projection failure, runtime failure or explicit
close sets the first terminal reason, discards queued items, detaches the listener
and wakes waiters. Every terminal path releases its active subscription slot,
including rollback of failed opening. An oversized opening baseline fails opening. The consumer must
open a new subscription to obtain current state; this is not durable event replay.
Dequeue is the delivery boundary: an item already claimed may return after close,
but no later item can be claimed. Close is idempotent and does not wait for the
application to finish processing an item.

The lock order is coordinator then subscription queue. `next` only holds the queue
lock and releases it while waiting. Detachment must never acquire the coordinator
while still holding the queue lock. Queue storage is bounded by count and encoded
UTF-8 bytes, and the runtime bounds active subscriptions. These limits do not bound
total heap: retained runtime state, in-flight projection and caller-held values
have separate costs. No throughput improvement is claimed by this design.

## Lifecycle and failure ownership

`open` returns only after validation, ownership acquisition and recovery complete.
The facade has OPEN, FAILED, CLOSING and CLOSED states. Admission, the OPEN check
and each coordinator call share the coordinator monitor with close. A check before
acquiring that monitor would allow publication after shutdown; current in-memory
storage alone does not prevent that.

Calls already admitted finish before resource teardown. A close racing with a new
call either follows that call or rejects it before admission. Closing terminates
subscriptions, cancels alarms and closes owned storage exactly once. Every cleanup
step is attempted and additional failures are retained with the original failure.
Concurrent/repeated close callers observe the same terminal result. Calls after
close fail explicitly; callers cannot revive the old handle.

No application-supplied resource is closed. The library installs no process-wide
shutdown hook and binds no network ports. The application owns when it opens and
closes the runtime. Ordinary filesystem/JDBC operations are synchronous; close
cannot promise a hard deadline against a stuck operating-system operation.

Synchronous storage loss during publication, read or subscription opening marks
the facade FAILED and terminates its subscriptions. An unexpected reconciliation
failure does the same conservatively. Malformed inputs and ordinary rejection
receipts do not fail the runtime; a read projection failure is reported separately
without pretending its value was delivered.

Freshness uses the production receipt clock and alarm scheduler. Introduce an
internal failure notification for a failed autonomous freshness turn: mark the
facade FAILED, terminate subscriptions and reject further operations until explicit
close/reopen. A scheduled-task exception must not silently leave consumers waiting
on a failed store. Subscription-local projection/overflow failure must not mark an
otherwise healthy runtime FAILED.

Stop owned timers without joining an alarm thread while holding the coordinator
monitor. Finish termination outside that monitor and report failure to terminate
within five seconds of starting the join. Startup failures preserve their original
cause, release any acquired ownership and attempt all acquired-resource cleanup.
Tests must cover failure before and after store acquisition, including failed
freshness recovery. No production/test pause switches enter the embedded artifact.

## One implementation, separate application packaging

Today the service's `runtime` classifier is an internal test artifact. Its POM and
class inventory include service/framework dependencies. The simulation host proves
that reconciliation can be driven directly; it does not yet prove a supported
framework-free library. The extraction starts from
[`ViewCoordinator`](../../zooglass/src/main/java/io/zooglass/runtime/ViewCoordinator.java),
[`RuntimeConfiguration`](../../zooglass/src/main/java/io/zooglass/runtime/RuntimeConfiguration.java)
and [`StoredJson`](../../zooglass/src/main/java/io/zooglass/runtime/StoredJson.java).
[`PublicationJson`](../../zooglass/src/main/java/io/zooglass/runtime/PublicationJson.java)
remains the strict admission parser; these internal classes are evidence for this
proposal, not an already supported embedding API.

PR #280 moved Spring construction and configuration resource loading into
`ServiceRuntimeFactory`, and Boot output limits into `ServiceJsonConfiguration`.
Reconciliation, strategies, receipt semantics, projection and storage remain shared.

The first packaging route is a distinct ordinary `io.zooglass:zooglass-embedded`
JAR with an independent consumer POM. Package an explicit audited closure of the
same compiled production classes plus the embedded facade. This is an artifact
boundary, not a claim that the source tree has already become separate modules.
Do not copy implementations or ask consumers to install the service artifact.
The audited closure uses Jackson core/databind and annotations, SLF4J API and
SQLite JDBC. The artifact supplies no logging backend.

```mermaid
flowchart LR
    factory["ServiceRuntimeFactory.java"] -->|Spring settings / resources| core["ViewCoordinator.java + shared strategies/storage"]
    api["EmbeddedRuntime.java"] -->|strict input / owned lifecycle| core
    api -->|bounded immutable snapshots| queue["EmbeddedSubscription.java"]
    timeline["TimelineRuntime.java"] -->|controlled internal clock / turns| core
    core -->|same compiled classes| service["Existing service + internal runtime classifier"]
    core -->|audited framework-free closure| jar["zooglass-embedded.jar"]
    api -->|public API| jar
```

Retain the existing service/classifier names, launch paths and internal semantics
used by timeline, projection and mutation proofs. If avoiding source duplication
or a dependency cycle requires a physical core module, stop at the first slice
and revise this design rather than expanding the extraction silently. A curated
artifact needs automated closure checks so its class list cannot drift unnoticed.

Package tests inspect class references and transitive dependencies, reject Spring,
Servlet, WebSocket server, Boot auto-configuration, logging backends and simulation
hooks, and compare shared class bytes with the service build. Reflective/service
loader/native dependencies need executable consumer checks as well as `jdeps`.
An isolated Maven consumer must resolve only the embedded artifact and declared
external dependencies, with no service/classifier installed and no Spring context.

Public API compatibility covers `io.zooglass.embedded` only. Internal classes that
Java permits callers to reference are explicitly unsupported. The initial artifact
is experimental while the project is pre-1.0; document breaking API changes and
require requalification for dependency/JVM changes. Maven Central publication,
release signing and a long-term compatibility policy are separate release decisions.
The implementation must still produce a genuinely consumable local artifact/POM.

## Four delivery slices and a stop condition

| Slice | Change | Acceptance before proceeding |
| --- | --- | --- |
| 1. Composition and packaging proof | Extract framework wiring; assemble audited plain artifact and independent POM; keep service/classifier contracts intact. | Dependency/byte parity, isolated consumer loading, existing service/timeline/projection packaging checks. Revise design if the closure cannot stay bounded. |
| 2. Runtime facade and persistence | Validated profile, immutable results, publish/read, memory/SQLite ownership and lifecycle, autonomous failure notification. | Admission/close races, startup cleanup, exact numbers, duplicate/partial-target outcomes, SQLite competing owner and process restart. No subscriptions advertised yet. |
| 3. Pull subscriptions | Atomic baseline, bounded FIFO, single reader, terminal reasons and lifecycle integration. | Baseline/update race, interruption, timeout, overflow/oversize, projection failure, storage/timer failure and shutdown tests. |
| 4. Adoption and qualification | Runnable ordinary JVM application, clean consumer preparation, supported-profile guide and finite parity report. | Complete example, artifact closure, standalone equivalence and explicit support/limits signed off in review. |

Plan for four implementation PRs after this design PR. Each must be a coherent,
reviewed change with its applicable checks green. The packaging slice is a
feasibility gate, not permission for an indefinite modularisation programme.

The example will be a small order-summary application consuming order and payment
inputs with explicit entity mapping and required contributions. It owns the runtime
inside its process, inspects every target receipt, reads the resulting snapshot,
uses a pull subscription, then closes and reopens SQLite. Replaying identical input
must produce the retained receipt without applying it again. Include a deliberate
partial-target rejection and overflow/re-subscription example. The host does not
pretend that its own order transaction shares ZooGlass's commit.

Use independent expected values, then compare the same admitted inputs with the
standalone service for receipt fields, public state, duplicate and partial-target
behaviour. Compare semantics rather than uncontrolled wall-clock timestamps. Existing
timeline proofs must continue exercising the same core; embedding itself does not
make an application's scheduling deterministic. Include freshness expiry with no
new input, expiry over SQLite downtime and clock-rollback restart evidence; do not rebuild the service from tests.

The programme ends with that supported profile, ordinary consumer example, passing
qualification and readable guide. HA, protected embedded tenants, callbacks,
coalescing, progress/facts, dynamic views, Spring convenience wrappers and other
JVM versions remain separately scoped extensions. They are not hidden fifth slices.

[Embedded facts and retirement](embedded-fact-controls.md) was accepted in PR #287.
Its core API was delivered in PR #288; recovery/interactions qualification was
delivered in PR #289. The ordinary fact consumer and final service-parity
qualification were delivered in PR #290.

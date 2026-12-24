# Verification and coverage

The delivered [deterministic timeline simulator](../workbench/docs/timeline-guide.md)
provides controlled-time execution, same-artifact replay and portable evidence
using ZooGlass's real runtime. Its supported families and qualification limits are
explicit. Timeline checks complement real-interface, browser, concurrency and
physical crash checks; they do not replace them. The
[explanation qualification](../workbench/docs/timeline-explanation-qualification.md)
checks recorded production decisions, and [authorisation acceptance](verification/authorisation.md)
covers protected serving and access loss.

See the [CI selection and validation workflow](ci-validation.md) for the
change-to-check baseline and optional development branch shortcuts.

The tests give evidence for particular behaviours. Coverage helps locate code
that hasn't been exercised; it doesn't establish that assertions are sufficient,
that every event ordering is correct, or that the service is production ready.

The [capability delivery record](verification/capability-delivery.md) connects
contracts, configuration, executable examples and demo coverage.

## Offline configuration inspection

`ConfigurationInspectionTests` compares read-only inspection with the production
parser for valid and invalid documents. Existing configuration suites retain the
service's validation contracts. `workbench/test/configuration-command.test.ts`
executes a prepared service JAR and checks the report schema, independently expected
effective policies/defaults, explicit equivalents, accepted nulls, exact long values,
priority order, redacted diagnostics and byte/encoding limits. It checks that valid,
invalid and usage commands finish without Spring startup or filesystem changes.
`configuration-templates.test.ts` adds literal expansion goldens, full-document
comparison, independently computed hashes, template grammar and origin diagnostics,
repeated expansion, exact numbers, limits and non-overwriting output. These tests
never build the JAR.

`configuration-authoring-qualification.test.ts` compares entire effective production
configurations, with explicit-default and changed-capacity controls. It runs expanded
sales through real service interfaces, restarts the same SQLite store, rejects an
incompatible but valid template revision, and reopens the original file to verify
the full snapshot/version and duplicate receipt. `configuration-guide.test.ts`
retains the direct-runtime orders/sales checks. The shared example runner contains
literal expected outcomes; it does not derive them from expansion.

## Publication ingestion

`PublicationFunctionalTests` sends publications through the real `/events` socket and
reads HTTP snapshots. It checks delayed events, reconnect retries, numeric-equivalent
duplicates, conflicting identities, history-limit rollback and rejection of removed version-prefixed routes.

The focused runtime tests cover strict parsing, configuration rejection, retention
floors, independent entities, concurrent retries, detached snapshots and processing
failures. A lost-acknowledgement test checks that retrying does not repeat effects.
Capacity failures leave both projected state and identity admission unchanged.

`NumericProjectionBoundaryTests` checks exact decimal persistence across SQLite
reopening and a later fact revision. Its literal cases include integer boundaries,
the supported precision/scale limits and extreme exponents. Rejected values leave
the version unchanged and permit a corrected publication with the same identity.

`SqliteServiceRestartTests` starts and closes the actual service twice against one
database. HTTP snapshots recover before new input, and source socket retries
receive the original committed version.

`SqliteRecoveryTests` covers retention, delayed updates after restart, source
identity, definition additions without backfill and exclusive ownership.
`SqliteFailureTests` injects a SQL failure after the stream row is written but
before the views complete. It verifies rollback, unavailable reads/writes, DOWN
health and successful recovery. Startup tests reject schema, configuration and
state corruption.

### Retained fact collections

The `Fact*Tests` suites cover grammar, first/latest revision selection, late policy,
unknown dependencies, limits, tombstones, retirement, mapping, presence and freshness.
Snapshot values and input payloads are checked for detached ownership. Memory and
SQLite cases exercise independent fields, receipts and retirement floors.

`FactServiceTests` uses the actual event and retirement sockets with HTTP snapshots.
`FactCrashTests` kills the process before and after retraction/retirement commits,
then checks collection, tombstone/floor and retry outcomes. Recovery tests also
exercise migration rollback and corrupted retained records.

### Receipt age

The receipt-age tests inject independent wall and monotonic clocks to check the
exact threshold, late history additions, duplicates, waiting views, priority
selection and restart uncertainty. Storage tests exercise schema migration and
failed expiry transactions. Process-death tests use a real source socket, wait
for the service timer during silence, and kill the service immediately before
and after its SQLite commit.

### Required contributions

`RequiredContributionTests` feeds the same events to partial and gated views,
checks the visible fields and versions, and fills and frees pending capacity.
`RequiredPublicationConfigurationTests` exercises startup validation and defaults.
`RequiredPublicationRecoveryTests` checks that invalid waiting rows fail startup.
`RequiredPublicationCrashTests` kills the service on either side of the SQLite
commit that releases a waiting view, then verifies the snapshot and retry receipt.

### Progress and late policy

`ProgressAcceptanceTests` uses real event/control WebSockets and HTTP snapshots
to contrast a delayed report, a report still missing after a watermark, and a
shared feed whose intervening sequence belongs to another entity. It checks
both the retained values and the service's gap/completeness metadata.

`ProgressCompositionTests` combines independent source progress, required-field
publication and receipt age in memory and SQLite. A silent order source becomes
stale while payment arrives and releases the view. Publication becomes ready,
but the order remains stale and its confirmed gap remains visible. Payment's
progress cannot close that gap, and retries cannot refresh the order. SQLite
recovery preserves the combined result. An injected clock avoids timed sleeps.

`ProgressStrategyTests` compares seeded arrivals against an independent received-set
model and checks interval bounds and concrete policy selection. `ProgressTests`
checks per-field late decisions, mapped source isolation, untracked feed offsets,
control-only state and status versions. `ProgressConfigurationTests` covers strict
grammar and rejects unsupported later policies. `ProgressFailureTests` covers
atomic limits, expired gaps, corrupted recovery and SQL rollback.

`ProgressMigrationTests` starts from literal schema-3 rows and checks preserved
values/receipts, unknown historical field outcomes and transactional migration
failure. Existing schema-1/2 migration tests remain active. `ProgressIngressTests`
separates malformed controls, processing failures and lost acknowledgements.
`ProgressCrashTests` uses the real control WebSocket and HTTP snapshots at all four
existing process-crash barriers, verifying confirmed/provisional gaps before retry
and field-specific late behaviour after restart.

### Source priority

`SourcePriorityConfigurationTests` checks concrete selector binding, strict grammar
and input-order normalisation. `SourcePriorityTests` exercises independent source
sequences, opposite priorities across shared views, identical-payload winner changes,
hidden persistence and delayed updates in memory and SQLite. `SourcePriorityFailureTests`
checks whole-publication rollback and rejects corrupt hidden candidates or winners.

`SourcePriorityCrashTests` runs real WebSocket publications and HTTP snapshots in
separate JVMs at all four commit/ack boundaries. It inspects hidden candidates
before retry, then verifies restored winners, original target receipts and continued
source-local ordering. It reuses the existing deterministic crash barriers.
Schema-1 and schema-2 migration fixtures verify preserved values, versions and receipts.

### Entity mappings and migration

`EntityMappingTests` checks cross-source convergence, view-local mapping/rejection,
exact receipt retries, sorted changed fields, history/arrival semantics, bounds
and immutable provenance. `EntityConfigurationTests` checks named resolver
selection, ambiguous mapping rejection, exact string keys, field grammar and
normalisation. Numeric mapping values must fail rather than silently coerce.

`EntityMappingFunctionalTests` sends three real source streams over WebSocket,
reads their converged HTTP snapshot and original provenance, then restarts SQLite
and verifies target receipts and delayed input. `EntityMigrationTests` uses an
independent literal schema-1 database, checks values/floors/versions and unknown
old outcomes, injects migration/write failures, and rejects corrupt provenance
and target records. The abrupt-termination tests below also assert original target
outcomes and provenance across commit boundaries.

### Abrupt process termination

`SqliteCrashRecoveryTests` launches the actual service in a child JVM, publishes
over WebSocket, force-kills it and starts a new service against the same database.
HTTP snapshots are checked before any republishing.

| Kill boundary | Expected recovery |
| --- | --- |
| After writing the stream row, before the view rows | Previous views, identities and retention floor. |
| After writing all rows, before commit | Previous state, with the interrupted publication still admissible. |
| After commit, before memory installation or acknowledgement | New state; retry returns the original committed version. |
| After the source receives its committed acknowledgement | New state; retry remains a duplicate. |

Every case then sends a delayed publication, a conflicting retry and a new update.
Latest values must not regress; history and arrival views must retain their own
semantics. This checks restored strategy state as well as database contents.

The test-only JDBC wrapper delegates to the real SQLite driver and signals exact
boundaries to the parent. The parent waits for that signal before killing, rather
than relying on sleeps. For the unacknowledged cases, it also waits for socket
closure and verifies that no reply was received.

```mermaid
flowchart TB
  test["SqliteCrashRecoveryTests"]
  process["CrashServiceProcess<br/>Launch, wait for markers, force-kill"]
  child["CrashTestService<br/>Real Spring application in a child JVM"]
  driver["CrashBoundaryDriver<br/>Pause around real SQLite calls"]
  client["PublicationTestClient<br/>Real source WebSocket"]
  test -->|owns process lifecycle| process
  process -->|starts from compiled test classpath| child
  child -->|registers test-only instrumentation| driver
  test -->|publishes and checks acknowledgements| client
  client -->|sends publications to child service| child
```

The child uses compiled classes and dependencies; tests never launch Maven.
These short-lived JVMs use first-tier compilation to reduce startup work. The
parent drains output on a dedicated thread and attempts a bounded thread dump
if a live child misses a marker deadline. Timeouts and cleanup bound child lifetimes. The instrumentation lives entirely
under `src/test` and is absent from the application JAR. These are process-crash
checks, not power-loss or faulty-filesystem tests. Child JVM execution is not
included in the parent JVM's JaCoCo report; the acceptance assertions provide
separate evidence.

Run just these checks from `zooglass`:

```sh
./mvnw --batch-mode -Dtest=SqliteCrashRecoveryTests test
```

## Field-update strategies

`ViewCoordinatorTests` covers staged update failure and identity/state rollback.
`SqliteFailureTests` and `ViewRegistrationTests` exercise failed storage writes,
recovery and the absence of delivery before a successful commit. These replace
the old store's copy-count fault injection with coordinator and storage boundaries.

`SharedPublicationStrategyTests` publishes one feed through `/events` and observes
latest/history subscriptions through `/views/live`. It checks startup and HTTP
registration, intermediate delayed-event results, duplicate/conflicting sequences,
and entity isolation. HTTP reads confirm the final retained payloads.

A separate marker event follows each tested input group on the same source socket.
Each subscriber's FIFO marker receipt bounds the preceding updates, so no-update
assertions use a processing boundary rather than a timed silence. The socket helper
assembles fragmented messages. Strategy/reference tests additionally cover field and
source scope, malformed values and precision boundaries.


`FieldStrategyTests` checks concrete selection, unchanged results, exact numeric
comparison, invalid sequences, equal-sequence conflicts and nested-value ownership.
It also reuses strategy instances across independent field states.

`GeneratedOrderingTests` retains the independent reference model, seeded delivery
orders and duplicate permutations. Configuration, snapshot ownership and functional
socket tests exercise the selected modules through the coordinator and service.

## Workbench component contracts

Workbench tests verify the harness itself as well as its use of real service
interfaces. `demo-step-planning.test.ts` asserts explicit step boundaries and
delays; `timeline-fault-validation.test.ts` checks accepted fault timeouts and
validation order. `scenario-view-validation.test.ts` checks view grammar and
detached matcher ownership. `namespace-scenario.test.ts` checks both declared
and runtime references while preserving client and domain identities.

`demo-unit/continuous-producer.test.ts` observes actual source WebSockets through
delayed, duplicate, lost, offline and quiet delivery. It checks ordered notices,
reconnection and idempotent cleanup, without implementing a substitute ZooGlass
reconciler. Existing controller, transport and process tests retain responsibility
for cancellation, admission and resource ownership. Java tests own reconciliation,
storage and recovery correctness; scenario checks observe their public results.

## Reproduce the reports

Use JDK 25 and Node 26, with dependencies installed as described in
[CONTRIBUTING.md](../CONTRIBUTING.md). From `zooglass`:

```sh
./mvnw --batch-mode clean verify
```

Open `target/site/jacoco/index.html`. XML and CSV reports are alongside it.
`clean` removes old execution data before collecting a local baseline. CI starts
from a fresh checkout and uses `verify`.

From `workbench`:

```sh
npm ci
npm run prepare:client
npm run prepare:outbox
npm run prepare:service
npm run test:coverage
npx playwright install chromium
npm run test:browser:coverage
```

On Linux, install Chromium with `--with-deps` if needed. Open
`coverage/standard/index.html` and `coverage/browser-host/index.html`. Each run
replaces its own report; it doesn't erase the other suite's results. Each also
produces `lcov.info` and `coverage-summary.json` for machine inspection.

CI uploads `zooglass-coverage`, `workbench-standard-coverage` and
`workbench-browser-host-coverage` artefacts. Download the archive from the
workflow run and open its HTML entry point locally. Uploads are attempted even
when checks fail, but setup failures or an interrupted test process can leave no
report. A report from a failed run is incomplete evidence.

## Measurement boundaries

- JaCoCo measures production Java code exercised by the Java test suite, including
  its real HTTP and WebSocket tests. It doesn't include the separate service
  processes started by Workbench scenarios.
- c8 measures Workbench `src/**/*.ts` in Node, including inherited Node child
  processes. Source maps attribute execution to TypeScript. Unloaded source files
  remain in the report with zero coverage; tests, dependencies, generated output
  and declaration files aren't counted as production source.
- The browser-host report measures Node orchestration during browser tests. It
  does **not** instrument the vehicle app or Workbench bridge JavaScript executing
  in Chromium. Those have behavioural tests, but no line/branch measurement yet.
- Standard and browser-host reports are separate views of the same Workbench
  source. Don't add or average their percentages. V8 and JaCoCo also count lines
  and branches differently; comparing their percentages as a quality ranking
  would be misleading. In particular, V8's branch denominator depends on which
  functions execute, so even the two Workbench reports have different denominators.
- No coverage threshold is imposed. Examine uncovered paths and the assertions
  protecting them before deciding what to test next.

## Initial baseline

Measured on 25 October 2026 against the production code at `13aba66`, with this
coverage configuration, macOS, Node 26.0.0 and JDK 25.0.5.0.2. These are recorded
observations, not a live badge or a promise that all platforms produce identical
counts. Consult CI artefacts for subsequent revisions.

| Suite and measurement scope | Tests passed | Lines | Branches |
| --- | ---: | ---: | ---: |
| Java service tests / production Java | 11 | 280/345 (81.16%) | 113/167 (67.66%) |
| Standard Workbench tests / Workbench TypeScript | 50 | 1,986/2,901 (68.45%) | 479/591 (81.04%) |
| Browser tests / Workbench TypeScript host | 19 | 76.38% | 69.64% |

The Java live-view request handler covers 9/20 branches (45%), the event input
handler 8/16 (50%), and the broadcaster 19/36 (52.78%). Request validation,
error responses and delivery failure handling need closer attention. The report
links uncovered lines to source; these figures identify investigation targets,
not a claim that every missed branch is a missing requirement.

The standard Workbench suite doesn't execute browser session/demo modules, while
the browser suite does. Conversely, the browser suite doesn't run the integration
CLI. The simple simulator CLI `src/index.ts` remains unexecuted in both reports.
High controller or observer line coverage still doesn't prove all lifecycle
interleavings or rendering states.

## Behaviour-to-test map

Paths below are relative to the repository. The named tests are starting points
for review, not a claim of exhaustive coverage.

| Behaviour | Existing evidence | Remaining gap |
| --- | --- | --- |
| Entity-scoped matching, field replacement and sequence policies | `zooglass/src/test/java/io/zooglass/runtime/ViewCoordinatorTests.java` and `SubscriptionFunctionalTests.java` check selected cases in the store and through real transports. | Seeded permutations and equal-sequence source/field isolation have direct strategy checks in `GeneratedOrderingTests.java`; concurrent transport cases are described below. Arbitrary orderings remain unproven. |
| Scenario execution through the service | `workbench/test/functional-scenarios.test.ts` executes every JSON scenario through a real service and checks HTTP views and client receipts. | Broader combinations and independent reference-model comparisons. Tests under `test/scenarios/` often validate fixture structure; those checks alone aren't service execution evidence. |
| Subscription, late delivery, duplicates and reconnect snapshots | Java functional tests, Workbench scenario execution and `test/browser/recovery-fixture.test.ts` exercise real connections. | Controlled browser peers now cover update/unsubscribe acknowledgement ordering, stale socket callbacks, both snapshot arrival orders and missing-snapshot cancellation. `test/browser/connection-loss.test.ts` checks automatic recovery against real ZooGlass, including source continuity and first snapshots. |
| Per-view freshness and retained data | `test/browser/states.test.ts` controls snapshot arrival and connection failures, including independent latest/history freshness. | Both snapshot arrival orders and old-generation message/open/error/close callbacks are checked in `test/browser/reconnection.test.ts`. Browser behaviour is tested but not instrumented for coverage. |
| Controller and executor lifecycle | `test/controller-*.test.ts`, `scenario-session.test.ts`, `zooglass-session.test.ts`, `browser-client-executor.test.ts` and browser lifecycle tests cover overlap rejection, cancellation, reset, partial setup and cleanup failures. | Reset and close now have a six-boundary matrix in `test/demo-controller-races.test.ts`. This is deterministic sequencing evidence, not exhaustive concurrency exploration. |
| Slow-client protection | `SnapshotOrderingTests.java` and `SnapshotIsolationTests.java` use blocked writes to check queue capacity, healthy-peer delivery and writer cancellation; `test/concurrent-clients.test.ts` also pauses a real receiver. | Bounded real transport pressure and concurrent entity streams are checked; extended soak tests and production capacity claims remain outstanding. |
| Invalid inputs and protocol errors | `test/scenario.test.ts`, host validation tests and selected Java validation cases. | The service and browser protocol matrices below cover rejection, continued processing, acknowledgements and timeouts. Broader schema fuzzing, resource limits and permissions remain separate work. |
| Demo rendering | `test/browser/assertions.test.ts`, vehicle/state tests and viewer-controls tests inspect DOM/SVG; deliberately broken rendering fails despite correct receipts. | These verify the demo's representation, not general consumer UIs or visual quality across browsers. |
| Resource and platform behaviour | Bounded reconnect/reset workloads, Java queue/writer cleanup and history observations; native lifecycle jobs and browser-engine recovery probes described below. | Extended soak/profiling, every OS/engine combination and mobile devices remain unverified. |

## Runtime consolidation checks

The old runtime's tests migrate as follows. Removal follows successful validation
of the corresponding coordinator, transport or strategy tests.

| Previous tests | Retained coverage |
| --- | --- |
| `ViewStoreOrderingTests`, `OrderingReference` | `strategy/update/GeneratedOrderingTests` and its independent reference; per-field states exercise real update strategies. |
| `ViewSnapshotOwnershipTests` | `delivery/SnapshotOwnershipTests`, for input, notification and queried values under all three policies. |
| `ViewFunctionalTests`, `SharedSourceStrategyTests` | `delivery/SubscriptionFunctionalTests` and `SharedPublicationStrategyTests`, using real publication identities and startup/runtime definitions. |
| `LiveViewBroadcasterTests`, `LiveViewIsolationTests`, `DeliveryFailureTests`, `ResourceBehaviourTests` | Corresponding delivery ordering, isolation, writer-failure and resource tests against the real coordinator. |
| `ViewStoreTests`, `ViewConfigurationTests` | `ViewCoordinatorTests`, `RuntimeConfigurationTests`, `PublicationJsonTests`, registration and functional tests. Obsolete payload-sequence grammar is replaced by explicit envelope identity validation. |
| `ViewStoreAtomicityTests` | Coordinator staged-update failures, SQLite rollback/recovery, and no notification after a failed commit. |

`SnapshotDeliveryTests` additionally checks retries, concurrent subscription,
expiry during admission, unsubscribe/rejoin and slow-client eviction.
`ViewRegistrationTests` covers no backfill, invalid/duplicate definitions, expanded
SQLite configuration recovery and activation of timed fact strategies.
`PublicSnapshotTests` checks that ordinary payload keys cannot be confused with
transport metadata and that fact projections retain their configured form.
Workbench's `runtime-configuration.test.ts` independently checks configuration
translation and rejects ambiguous source competition or payload-based ordering.

## Client recovery acceptance

`ClientRecoveryAcceptanceTests` uses real source, viewer and retirement sockets.
It checks what the viewer missed while disconnected, the first snapshot on
reconnect and the following live update. It then restarts ZooGlass with the same
configuration. SQLite restores both the scoreboard and a retirement made before
any goal arrived. Memory starts each match at version zero.

A separate case expires a publication identity and fills an ordered history.
The returning viewer receives the two accepted entries. The source receives
`outsideRetention` when retrying the old identity and `historyLimit` when
trying to append a third entry.

`SnapshotDeliveryTests` covers concurrent subscription and commit.
`SlowClientDeliveryTests` controls writer progress to check queue behaviour.
Workbench's `concurrent-clients.test.ts` compares source receipts with the healthy
viewer's versions while a second receiver stalls, then reconnects a viewer.

## Generated ordering checks

`GeneratedOrderingTests` runs 64 fixed seeds. Each shuffles 82 deliveries across
two entities and two matching sources, with exact duplicates, equal-sequence
conflicting payloads, invalid sequences and unmatched source/type combinations.
Every delivery prefix is checked, including changed-view notifications and the
absence of state for an untouched entity. Separate fields isolate each source;
a shared test field exercises numeric tie handling. Runtime source competition is
separately tested with explicit source priorities; independent sources do not share
a publication sequence space.

The independent `OrderingReference` recomputes expected state from the received
prefix using numeric keys and first-arrival values. It doesn't call production
ordering helpers or inspect retained strategy state. Sequences include negative
and fractional values and adjacent integers beyond double precision. A separate
check enumerates all 24 index permutations of three positions and one duplicate;
a focused conflict example makes the first-accepted-payload rule visible.

A failing generated case reports its seed and the first failing prefix. Reproduce
one seed from `zooglass`:

```sh
./mvnw --batch-mode -Dtest=GeneratedOrderingTests -Dordering.seed=17 test
```

The seed selects the generated case; the two fixed checks still run. The prefix
removes the irrelevant suffix, but there is no automatic minimal-case shrinker.
These are sequential strategy tests, not proof of concurrent socket behaviour or
complete coverage of every numeric value and event combination. Existing real
HTTP/WebSocket and Workbench tests continue to cover transport integration.

## Reconnection and lifecycle boundaries

The controlled peer in `test/browser/support/view-peer.ts` supplies real WebSocket
messages and can hold an acknowledgement until a test releases it. The browser
reconnection tests cover:

- Latest-first and history-first snapshots after reconnect, with the other view
  retaining its old value and freshness label until its own snapshot arrives.
- Late message, open, error and close callbacks dispatched explicitly on the old
  real socket. Fresh data must still arrive through the replacement socket.
- A missing snapshot remaining pending until session closure cancels its check.
- An update arriving before unsubscribe acknowledgement, followed by a new
  subscription that requires a fresh snapshot.
- Connection loss while subscribe or unsubscribe acknowledgement is pending:
  reject the operation, fail the run and retain the failed page for inspection.

A separate executor check proves that reconnect clears buffered old receipts and
that a late old-generation observation with a high index cannot suppress a valid
current receipt. These checks don't rely on a sleep to establish event ordering.

`test/demo-controller-races.test.ts` pauses a fake owned run at six explicit
boundaries: source delivery, HTTP check, client receipt check, disconnect,
reconnect and resubscribe. At each boundary, both Reset and Close must cancel the
run, drain the active action, then clean up. Reset can acquire its replacement
only afterwards, and the replacement starts with zero progress and can advance.
Existing tests cover acquisition cancellation and cleanup failure. The matrix
checks controller ownership independently of browser scheduling; existing
real-service/browser reset and recovery tests remain integration evidence.

These are bounded cases, not a claim that every possible interleaving has been
explored. Automatic retries and the proxy fault gate have separate browser integration coverage.

## Concurrent clients and backpressure

`test/concurrent-clients.test.ts` starts real ZooGlass processes and WebSocket
clients. Two source connections deliver 50 updates each to different entities
while another viewer disconnects. Each healthy viewer must receive every update
in its stream and no other entity. The replacement viewer receives the current
snapshot. An unsubscribe check uses a later update on another subscribed entity
as a processing/delivery barrier, rather than a sleep to infer absence.

A second case pauses one receiver after subscription and sends 2,048 updates with
4 KiB of padding each, awaiting the healthy subscriber's receipt after every send.
Compression is disabled so the padding creates actual transport pressure. The
slow receiver must disconnect within the bounded test; the healthy subscriber
continues, and a replacement receives the current snapshot and subsequent update.
HTTP state is checked too. This is about 8 MiB of payload plus protocol overhead,
not a throughput benchmark. It depends on the tested transport/platform buffers;
it does not establish a universal eviction time or byte threshold.

The service requests close status `1013` on queue overflow. A blocked real socket
can instead observe `1006` if the close frame cannot reach it after a write is
cancelled. The network test accepts either outcome; it does not promise delivery
of the close frame. `SnapshotIsolationTests` deterministically checks the server
requesting `1013`, the exact 128-message queue limit while the writer is blocked,
continued healthy delivery, and interruption of writers during removal. These
are complementary forms of evidence, not interchangeable measurements.

`OutboundQueueTests` checks exact UTF-8 byte limits, all-or-nothing admission
of the opening pair and replacement order across subscriptions.
`SlowClientDeliveryTests` holds a writer in flight while a client subscribes
again. The assertions distinguish the two baselines, ordinary updates and
control messages, and verify the requested 1009 and 1013 close codes. The tests
also exercise unchecked transport encoding failures and check that two subscribers
receive the same prepared ordinary update.

The tests close all owned sockets and services even on assertion failure. The
network cases establish bounded-run cleanup and isolation; extended memory and
resource behaviour is still separate work.

`SnapshotWriterFailureTests.java` protects serialisation failure, write failure followed
by close failure, and a late failure from a replaced writer. The tests first passed
against the original broadcaster, then against the extracted subscription index
and outbound writer. They check removal, healthy-peer delivery, re-registration
and replacement-writer survival through the broadcaster interface. Resource tests
still inspect both membership maps inside the subscription index and the writer
registry, checking queue release and cancellation as before.

## Invalid protocol and partial failure

`test/protocol-validation.test.ts` exercises the real service over HTTP and
WebSocket connections. Its cases distinguish three existing behaviours:

| Boundary | Rejection rule checked | Continuation evidence |
| --- | --- | --- |
| Live-view requests | Malformed JSON, non-object requests, missing/non-text/blank required fields, unknown action and unknown view return an error. | A separate subscriber receives an update after every rejection; the rejected connection can later subscribe, receive snapshots and unsubscribe. Repeated subscribe must not duplicate fanout; repeated unsubscribe remains usable. |
| Source events | Malformed JSON/envelopes, missing/non-text/blank identifiers, non-object payloads and missing/non-numeric sequences do not change the ordered target view. | A valid barrier event follows each invalid message on the same source socket. Its receipt establishes that processing continued before HTTP state is checked. Later valid data changes the target. |
| Runtime view definitions | Invalid fields, matchers and ordering return HTTP 400 without reserving the view ID or registering part of the definition. | A same-source barrier precedes the absence check; a corrected definition with the same ID returns 201, a duplicate returns 409, and later events reach its subscriber. |

`test/browser/protocol-failures.test.ts` supplies malformed JSON, acknowledgements
with the wrong entity/view/action, duplicate acknowledgements and a snapshot
before acknowledgement through the controlled peer. Each must fail the browser
run, refuse further actions and retain the failed page for inspection. A fresh
session then receives a valid snapshot. A separate case withholds acknowledgement
to exercise the actual five-second deadline, then verifies that caller cancellation
closes the retained page. A duplicate acknowledgement may arrive after the first
command completed; that does not make the run successful.

These tests preserve the current contract. Service source validation does not
send error acknowledgements; the browser demo deliberately fails on unexpected
protocol traffic. They do not introduce automatic recovery from malformed data.
Existing `test/scenario-session.test.ts` and `test/zooglass-session.test.ts` cases still cover partial client/source setup,
cleanup continuing when one executor close fails, startup failure and cancellation;
`test/controller-lifecycle.test.ts` checks that failed cleanup prevents replacement.

## Sustained activity and resource ownership

Run the additional bounded lifecycle workload from Workbench:

```sh
npm run test:resources
```

It uses JDK 25 and installed Chromium, runs serially, and is separate from both
coverage suites. CI runs it after the browser suite. These two cases perform:

- Fifty real client connections/reconnections, each consuming a burst of 25
  updates. Every new subscription after the first must receive current state.
  Each close leaves a closed socket, an empty consumed receipt buffer and no
  connection-acquisition listener on the shared caller cancellation signal.
- Five complete browser demo runs, alternating mouse and keyboard Reset after the initial host-side start, each with an empty service
  baseline and two checked steps. Old browser connections and pages close; old
  host/service addresses stop responding. Final shutdown is checked too.

Java `SnapshotResourceTests` runs with normal Maven verification. Across 100
blocked-writer sessions, each with 25 queued updates, removal must interrupt the
writer and empty its queue plus all three subscription/writer registries. The
executor must terminate after broadcaster shutdown. This uses white-box checks
of resource ownership: they will need updating if those internals are refactored,
but should retain the same cleanup guarantees.

A separate history workload grows to 100, 500 and 1,000 positions and replays all
received positions at each checkpoint. It checks exact ordered contents, unchanged
state after duplicates, and serialized size below `64 × positions + 256` bytes
for this deliberately small sequence-only fixture. That generous linear bound is
a regression check for this fixture, not a limit on application payload sizes.

Maven writes `target/resource-observations.json`, included in the
`zooglass-coverage` CI artefact alongside `site/jacoco/`. It contains position
counts, serialized state size and JVM heap-used observations. In the initial local
run on JDK 25.0.5.0.2, serialized snapshots were 1,652, 8,452 and 16,953 bytes;
heap-used observations were approximately 90, 75 and 134 MB respectively.
Heap observations include temporary allocations, other tests and garbage
collection timing. There is deliberately no flat-heap assertion or arbitrary
heap tolerance; the decreasing middle sample illustrates why that would mislead.

These tests distinguish intended retained history from reachable queues and
subscriptions that should disappear. They do not measure retained object size,
prove an absence of every memory leak, or establish long-running throughput.
History still grows without a production retention policy. Resource workloads
are bounded and reproducible; extended soak/profiling remains a separate diagnostic
if later evidence calls for it.

## Platform and browser scope

The normal demo launcher owns a Playwright Chromium process. It has no browser
selection option. CI uses the pinned Playwright version and current GitHub-hosted
runner images, with Node 26 and JDK 25:

| Environment | Checks |
| --- | --- |
| Ubuntu / Chromium | Full standard and browser suites, plus bounded resource workloads. |
| macOS / Chromium | Fifty real reconnects and five complete demo runs, including mouse/keyboard Reset and shutdown. |
| Windows / Chromium | The same native lifecycle workload, including real JVM process-tree termination. Simulated Windows shutdown tests remain separate unit evidence. |
| Ubuntu / Chromium, Firefox, WebKit | Focused real-service recovery fixture: late and duplicate delivery, disconnect, updates while offline and current snapshots after reconnection, with independent rendered checks. |

The browser suite also runs the [viewer checks](verification/2026-12-23-browser-viewer.md)
and selected Order and Sports scenarios in all three engines. Install all three
before running `npm run test:browser`. The separate vehicle recovery matrix
selects one engine per job.

The engine probe uses the existing browser host and executor directly; it does
not add another production launcher. From Workbench, install the desired engine
and run the probe (Chromium is the default):

```sh
npx playwright install --with-deps firefox
WORKBENCH_TEST_ENGINE=firefox npm run test:engines
```

In PowerShell, set `$env:WORKBENCH_TEST_ENGINE = "firefox"` before
`npm run test:engines`. Use `webkit` or `chromium` for the other engines.
`npm run test:resources` reproduces the native lifecycle workload.

These are specific CI scopes, not a complete OS/browser support matrix. Firefox
and WebKit are compatibility probes, not supported choices in the interactive
launcher. Branded Chrome/Edge, installed Safari, mobile Safari/iOS, Android,
headed desktop interactions and other OS/version combinations are not verified
by these jobs. Playwright WebKit on Ubuntu is not proof of Safari behaviour.

Reset checks register for page closure before input, tolerate only the recognised
closed-target input errors after closure, and wait for a different ready run.
These include the Windows `locator.click: Browser closed` message.
`test/demo-unit/reset-input.test.ts` checks both recognised forms, rejection while the old
page is open, continued waiting for replacement readiness and propagation of
unrelated input errors.
Other input failures still fail. Readiness polling has a deadline and reports
controller state; it does not guess a startup delay. The five-run workload repeats
both mouse and keyboard Reset twice and verifies old endpoints are unavailable.
There are no automatic test retries. Independent matrix jobs continue after a
failure so one platform cannot hide results from another.

Failures retain test output. Reset failures additionally attempt to save controller
state and a screenshot; recovery-probe failures attempt a screenshot and Playwright
trace under `test-results/`, uploaded by CI. Launch failures may have no page or
trace to capture. Open a downloaded trace with `npx playwright show-trace <file>`.

## Work that follows

The [verification review](verification/2026-10-25.md) records fresh-checkout
results, coverage changes, deliberate regression checks and remaining gaps. It
was accepted in [PR #46](https://github.com/sproates/zooglass/pull/46). The
[readability plan](plans/readability-refactor.md) maps proposed extractions to
protecting tests and keeps core protocol verification independent of demo UI checks. Real data-path fault injection and automatic retry now have focused browser
coverage, including outage reset and deadline expiry. These browser fault tests do not establish authorisation behaviour; the
separate [authorisation acceptance](verification/authorisation.md) covers the
delivered permission checks and access-loss behaviour.

Use the stronger suite to protect subsequent readability refactoring. Production
and test modules both need clear responsibilities, explicit lifecycle ownership
and manageable complexity. Keep refactors reviewable and preserve behaviour;
coverage percentages alone aren't the acceptance criterion.


## Scenario parser refactor checks

`test/scenario-validation.test.ts` protects validation order, duplicate runtime
view declarations, forward references and input timeline order. It also preserves
the different null rules for HTTP and client view checks. These tests passed
against the original parser before extraction and exercise the public
`parseScenario` entry point. The existing every-scenario integration tests still
execute fixtures through Workbench and the real service.

The later composition extractions and independent core command are described in
the [readability plan](plans/readability-refactor.md).


## Run coordination refactor checks

`test/session-http.test.ts` exercises the session through a local HTTP server.
It checks encoded view/entity paths, polling through unavailable or stale results,
absence checks, malformed JSON followed by a successful action, and definition
request bodies and status handling. These cases passed before moving the HTTP
operations to `view-http.ts`.

`test/demo-step-groups.test.ts` checks setup, source and connection checkpoints
through the controller, including reset to the first step and rejection of a demo
with no source event. These cases also passed before extraction. Pure planner
checks then protect the delay from the previous checkpoint's final timestamp,
equal-time boundaries and the first delay when there is no setup.

Existing controller tests retain pause/resume timing, overlap rejection, failure
handling and the six-boundary reset/close matrix. The extraction does not change
timer ownership or replace Workbench's orchestration.


## Browser composition checks

`test/browser-host.test.ts` supplies an inventory identity and in-memory HTML.
Existing origin, route-token, registration, duplicate-client and control-loss
checks therefore exercise the host without vehicle assets. It also verifies
that the supplied page is served and an unsupplied vehicle script returns 404.

`test/browser/composition.test.ts` supplies a minimal non-vehicle page and script
to the owned browser session. A local WebSocket upstream sends an inventory
receipt; the existing browser executor and scenario session verify it. The test
checks registration, cleared URL credentials and host/page cleanup. The fixture
now imports the shared browser bridge, supplying only a small data client. This
establishes shared-bridge composition but not ZooGlass projection correctness;
existing real-service scenario suites continue to cover those service interactions.

Vehicle browser checks retain their assertions and now explicitly select the
vehicle composition module. The independent core command is described below.

`test/browser/driving-resize.test.ts` exercises the continuous viewer in Chromium
and WebKit. The map starts small before Leaflet creates its tiles, then a
parent-only resize exceeds the loaded tile footprint while new responses are
held. This avoids depending on asynchronous removal of previously loaded tiles.
The loading notice changes footer height and resizes the map again; the page must settle without ResizeObserver loop errors. The test also
places pagehide between observer delivery and its scheduled animation frame,
checking cancellation on final teardown and continued updates after persisted
pagehide/pageshow. These synthetic events test lifecycle handlers, not actual
back-forward cache eligibility or restoration. Existing continuous-driving tests
retain marker geometry, reconnect and late-viewer assertions.


## Shared bridge protocol checks

`test/browser-bridge.test.ts` drives registration and commands with a fake control
socket and injected client. Six cases protect cached completion replay, mismatched
ID reuse, stale identities, invalid commands, overlapping actions, failure/retry,
the 256-command bound and client cleanup on control loss. These wire-contract
checks passed against the original bridge before extraction and against the
shared function afterwards. The final fixture needs no DOM or vehicle module.

The inventory browser composition test now uses the shared bridge. Existing
vehicle browser tests continue to exercise controls, rendered state, recovery
and cleanup through the vehicle bootstrap. Bridge code is behaviourally checked
but remains outside the c8 `src/**/*.ts` coverage scope.


## Client binding checks

`test/demo-unit/subscription-client.test.ts` loads the compiled protocol module with a
controlled socket and an inventory binding, without a DOM. Eight cases cover
non-vehicle subscriptions and callback-before-receipt ordering, application
policy rejection without a socket write, snapshot callback failure, stale socket
callbacks after reconnect, and pending acknowledgement rejection on connection
loss. Review regressions also cover a throwing connected-state callback, a
throwing error-state callback during cleanup, and a throwing subscription callback
while its acknowledgement is pending. Each command must reject and the socket
must close rather than leaving the command pending. Existing browser tests still
check real transport and the vehicle renderer.
These focused checks are protocol boundary evidence, not a substitute for those
integration checks. The browser module remains outside the current c8
`src/**/*.ts` coverage scope and requires the existing browser TypeScript build.
The independent core command is described below.


## Shared demo ownership checks

`test/demo-unit/automatic-demo.test.ts` protects browser/scenario startup failure, execution
failure, visible inspection before teardown, interruption during delay or the
completion wait, and cleanup after scenario closure fails. These eight cases
passed against the original automatic path before the shared run extraction.
`test/demo-unit/vehicle-run.test.ts` adds four checks for repeated open/close, closure without
a scenario, aggregation of cleanup errors and cancellation of pending setup.

The small fixture in `test/support/automatic-demo.ts` transpiles the real entry
point and run owner with controlled service/browser/session boundaries. It tests
control flow without starting a second orchestration system. These VM checks do
not contribute source coverage to c8. Existing real-browser tests, including
interactive and automatic CLI interruption, retain process and transport evidence;
the controlled cases are not substitutes for those integration checks.


## Independent verification and reuse evidence

| Command | Scope | Vehicle build | Browser engine |
| --- | --- | --- | --- |
| `npm run test:core` | Scenario, real service/protocol, controller, Node host and controlled bridge checks | No | No |
| `npm run test:demo-unit` | Demo assembly, reset helper and browser subscription client unit checks | Yes | No |
| `npm test` / `npm run test:coverage` | Both groups above, preserving the standard suite/report | Yes | No |
| `npm run test:browser` | Real browser transport and demo rendering integration | Yes | Chromium, Firefox and WebKit |

Verified on 25 October 2026 in a fresh checkout before any vehicle build:
`npm ci` and `npm run prepare:client`, then `PLAYWRIGHT_BROWSERS_PATH=<fresh-absolute-directory> npm run test:core`.
All 95 core tests passed. The temporary browser directory was empty before and
after the run, and `demos/vehicle-tracker/dist` did not exist before or after.
No browser executable path or branded channel bypass occurs in the core execution
path. The Playwright npm package can remain installed as a development dependency;
the core command neither installs nor launches its engines.

The 24 relocated demo-unit tests remain in the full 119-test standard suite.
The same assertions are retained; only their relative imports and suite selection
changed. CI collects coverage during the empty-cache/no-build core check, then
adds demo-unit coverage with c8's `--clean=false`. Each group runs once; the
second report combines both groups. The core check still precedes any vehicle
build, preventing a previous build from masking a new core dependency.

### CI turnaround

Linux browser jobs use the official Playwright image, with browsers and system
libraries already installed. Keep its version in `.github/workflows/workbench.yml`
aligned with the pinned Playwright package when upgrading. This removes the
per-job system package installation; pulling the image still depends on the
network. Container Maven runs use GitHub's mounted home directory so dependency
and wrapper downloads use the repository restored by `setup-java`. macOS and
Windows lifecycle jobs continue to run natively. Each job packages ZooGlass once
before starting service tests. Parallel sessions then launch the same JAR without
Maven or compilation; the tests themselves remain concurrent. Native lifecycle
jobs also check concurrent artifact-only launches from a path containing spaces.

New PR revisions share a concurrency group and cancel obsolete runs for that PR.
The [baseline map](ci-validation.md) selects checks by changed files. Development
PRs can use `core-ci` or `no-ci` branch segments. PRs into main ignore those
shortcuts and must pass the baseline checks against current main. CI does not
repeat them after merging.

Compare job setup time and test time separately when changing CI. Do not remove
behavioural checks to improve a timing number. The PR #57 reference run took
3 minutes 34 seconds for standard verification, including a redundant 93-second
core run. Its WebKit dependency download stalled for over 14 minutes; retrying
the job took 1 minute 19 seconds. These are individual observations, not a timing
guarantee or an agreed performance budget.

Dependency review finds concrete vehicle assets/IDs and rendered observers in
the vehicle composition modules and demo entry points. The scenario, transport,
host, bridge and controller modules do not import those bindings. The existing
all-scenario test still executes non-vehicle scenarios (including order fulfilment
and sports betting) through real ZooGlass. The inventory browser fixture uses the
shared host, bridge, executor and ScenarioSession with its own assets and identity;
it verifies receipts and cleanup, not a second showcase UI. These establish the
planned dependency/reuse boundaries without introducing a plugin system.


## Test organisation

The core tests remain selected by `test/*.test.ts` and `test/scenarios/*.test.ts`.
The former mixed controller and session files are grouped by responsibility:

| File | Behaviour under test |
| --- | --- |
| `controller-lifecycle.test.ts` | Step completion, replacement, startup cancellation and cleanup failure |
| `controller-playback.test.ts` | Play/pause timing, ordering and failure |
| `controller-interventions.test.ts` | Manual actions, exploratory state and reset |
| `demo-controller-races.test.ts` | Reset/close at the six execution boundaries |
| `scenario-session.test.ts` | Client/source binding, cancellation and session cleanup |
| `zooglass-session.test.ts` | Child-process health, termination and configuration cleanup |
| `module-imports.test.ts` | Importing reusable modules has no startup side effects |

Small helpers in `test/support/` supply explicit gates, a local HTTP/WebSocket
peer and a process fixture. The process itself is readable JavaScript under
`test/fixtures/process/`, rather than code embedded in a string. Tests still own
the action sequence and expected results; helpers do not calculate expected view
state or introduce another scenario runner. Cleanup hooks release gates and close
sessions even when an assertion fails.

The existing browser reconnection group and Java functional tests retain their
cohesive protocol scenarios. They have bounded setup/cleanup and independent
assertions; splitting them solely to reduce line counts would scatter related
behaviour. Pause timing checks retain real elapsed-time assertions because elapsed
time is the behaviour being tested.


## Refactor acceptance

The [26 October refactor review](verification/2026-10-26-refactor.md) records the
post-extraction fresh-checkout results, dependency and ownership review, coverage
comparison, CI turnaround and remaining harness risks. The earlier review remains
the pre-refactor baseline; neither document is a live test-status dashboard.


## Vehicle recovery acceptance

The [recovery acceptance record](verification/2026-10-26-recovery.md) maps the
six deliberate-action steps and unexpected connection-loss scenario to their
service, transport and browser evidence. It records the checked source revision
and keeps whole-demo acceptance and broader recovery guarantees separate.


## Prebuilt service launch boundary

Before running Workbench service, browser, resource or engine tests, run
`npm run prepare:service` from `workbench`. It packages
`zooglass/target/zooglass.jar` using the Maven wrapper, skipping Java
test compilation/execution. Java tests remain a separate `./mvnw verify` step.
The CI jobs each prepare once before their test commands; no test-session or
Reset path invokes the build. The same boundary applies to connected CLI runs
and the vehicle demo. Print-only simulation and demo-unit checks do not need it.

Startup checks that the JAR exists, then launches Java directly with per-session
ports and temporary view configuration. `JAVA_HOME/bin/java` is preferred when
set, otherwise `java` must be on PATH. There is no freshness check against source
files: rebuild explicitly after Java changes and stop sessions before replacing
the artifact. A missing artifact produces preparation instructions, not a hidden
build. Build failures therefore happen during preparation, before concurrent tests.

`test/prebuilt-service.test.ts` copies only the JAR into a path containing spaces,
starts two sessions concurrently with different definitions, checks state isolation,
then replaces a session and checks fresh state. The directory has no Maven wrapper,
POM or sources. It verifies the artifact is unchanged and no build outputs appear.
Existing startup-failure, cancellation, forced shutdown and browser Reset/resource
checks retain their responsibilities. Native Windows lifecycle results come from
CI; POSIX process fixtures and mocked Windows decisions are separate evidence.

Earlier verification records describe their historical Maven launch path. This
change replaces that path rather than masking concurrent compilation with retries
or serialising tests. The process launcher cannot write shared Java class files
because it does not start a compiler.

Local validation of this change on macOS with Node 26 and JDK 25: explicit JAR
preparation, 138 standard tests, 46 browser tests, both resource workloads and
106 Java tests passed. Type checks, lint, formatting and the Workbench build
also passed. The artifact-only test passed again after its failure-cleanup
handling was tightened. Native Windows and Linux engine evidence is supplied
by the PR's CI; local results do not substitute for those runs.

## Numeric fact projections

`FactSumTests` checks exact decimal totals, first and latest revision policies,
withdrawals, retry identity, atomic overflow rejection and SQLite recovery.
`FactServiceTests` reads the collection and score over HTTP after sending a
retirement over the control socket.

### Combined match correction acceptance

[MatchCorrectionAcceptanceTests](../zooglass/src/test/java/io/zooglass/runtime/MatchCorrectionAcceptanceTests.java)
runs one match feed against two views using the real event, progress, retirement and
subscription sockets and HTTP snapshots. Each view publishes a goal list and
the sum of its active goals’ points.

| Source action | First accepted fact | Latest revision |
| --- | --- | --- |
| Credit Player A with one point | A, score 1 | A, score 1 |
| Correct the scorer to B and the value to two points | A, score 1 | B, score 2 in the same live update |
| Advance progress through publication 4, with publications 2 and 4 missing | Confirmed gaps 2 and 4 | The same gaps; score remains 2 |
| Withdraw the goal and kill the service after commit, before acknowledgement | A, score 1 after restart | Empty list, score 0 on resubscription |
| Retry the withdrawal, create and correction | A, score 1 | Empty list, score 0 |
| Deliver missing publication 2 after restart, carrying an older revision | Immutable fact, score remains 1 | Obsolete revision, score remains 0 |
| Retire births below 2 in both corrected fields, then send revision 4 for birth 1 | A, score 1 | Outside retention, empty list, score 0 |

Both views recover their confirmed gaps and watermark with their values. The
delayed publication fills gap 2 and marks the source’s watermark promise as
violated, even though neither field accepts its revision. Gap 4 remains visible.
The subscribed consumer receives that status change without resurrecting a goal.

An exact retry within the publication identity window returns a duplicate
acknowledgement. Once a field’s retirement floor passes a birth, even a higher
revision cannot restore it in that field. The other view keeps its own floor.
[FactCrashTests](../zooglass/src/test/java/io/zooglass/runtime/FactCrashTests.java)
separately checks both sides of the retirement commit boundary.

Run the combined check from `zooglass/` with
`./mvnw -Dtest=MatchCorrectionAcceptanceTests test`.

## Authorisation

The [authorisation acceptance record](verification/authorisation.md) maps the
requirements to HTTP/WSS, grant-deadline, tenant-store and browser checks, with
commands to repeat them. It separates exact release-cutoff evidence from the
client's visible access-loss outcome.

## PostgreSQL ownership and HA transport

The [PostgreSQL guide](../zooglass/docs/postgresql-storage.md) describes the explicit
real-database gate. Java CI runs it after preparing test classes. The owned Docker
fixture runs `PostgresStaticStoreIT`, `PostgresOwnershipIT` and `HaTransportIT`:
complete-state recovery, uncertain commits, corrupted evidence, ownership,
protected TLS transport, readiness contention and HTTP grant cutoffs.

Workbench CI separately runs the [Node client](../workbench/docs/ha-client.md)
against the prepared Java service and an owned PostgreSQL fixture over real TLS.
Focused client tests cover stale callbacks, exact numbers, retained retries and
bounded recovery. The [service guide](../zooglass/docs/ha-service.md#verify-locally)
gives repeatable commands. Tests never build Java. This is integration-branch
transport evidence. The [HA fault harness](../workbench/docs/ha-fault-harness.md)
adds fourteen fixed two-process and real-proxy cases, including protected access,
actual service fault barriers and owned-resource cancellation. Prepare Java, the
test fault agent and capture controls explicitly; `npm run prepare:ha` prepares
Node modules only. `npm run ha:run -- --output NEW_DIR` runs the fixed acceptance
set without building Java. The separate `test-postgresql.py --ha-controls` check
must detect both prepared read-fence controls. One complete acceptance run does
not replace the [normal/additional-pause qualification campaign](../workbench/docs/ha-qualification.md).
Its offline auditor compares both reports with frozen manifest and prepared identities,
checks observations, pause evidence and controls, and rejects incomplete evidence.
CI runs the focused Python audit tests in the static Workbench job.

### Dependency cache warming

Java jobs first try the exact dependency cache. If a POM or cache-policy change
makes that key unavailable, they restore an older Maven dependency seed for the
same operating system and architecture. The path and archive compatibility must
also match. This avoids discarding existing external dependencies whenever a PR
adds an example POM. A fallback is not an exact hit: the main warmer still resolves
the current dependency set before saving its new key. Maven resolves the versions
requested by the current checkout; new dependencies still require network access.

The standalone RabbitMQ probe also consumes this prepared repository using its
`--seed` option. It checks its independently pinned JAR digests and fails on missing
or corrupt content instead of falling back to another Central download. Its tests
mock compilation and network access; actual compilation remains explicit preparation.

Only trusted-main warming saves dependency caches. PR consumers restore without
saving, and every restore is followed by removal of `io/zooglass` artifacts so
stale project builds cannot satisfy validation. A total cache miss remains a normal
cold build, not a skipped check. Fallback restoration does not retry any tests.

The trusted-main Maven warmer resolves external dependencies for the core and
adapter reactors without building ZooGlass. The core's explicit `ci-dependencies`
profile also resolves Surefire's dynamically selected JUnit provider and the managed
JUnit launcher. Their versions come from the same parent dependency/plugin management
as normal tests. The profile is inactive during ordinary builds and tests; warming
runs dependency resolution only. A cold cache still requires Maven
Central access. If Maven reports only recognised artifact-transfer HTTP 429, 502,
503 or 504 failures, the failing resolution stage gets at most two retries, after
15 and 30 seconds. Retries use `-U` to recheck cached transfer failures and retain
successfully downloaded dependencies; completed stages are not repeated.

Other or mixed errors, process failures and exhausted retries fail the job. No
partial cache is saved on failure, and project artifacts remain forbidden. The
existing 15-minute workflow limit applies. Each invocation's output is buffered
with a 16 MiB limit per output stream and printed when it finishes; output overflow
fails immediately. This policy is specific to dependency warming, not test retries.

# ZooGlass roadmap

Last reviewed: 29 December 2026.

We are building configurable ways to maintain useful live views when events
arrive late, go missing, conflict or are corrected, and when services or clients
reconnect. The [capability delivery record](docs/verification/capability-delivery.md)
links the implemented policies to their configuration, tests and examples.

## Demo delivery

Fleet, Order and Sports make the runtime capabilities visible through real
service views and simulated source activity. All three have continuous and
interactive experiences.

- [Fleet](demos/vehicle-tracker/README.md): delayed, duplicated and missing position
  reports, source silence and current snapshots for returning viewers.
  The [local operator map](workbench/docs/fleet-operator.md) adds adjustable
  feeds and side-by-side freshness limits.
- [Orders](demos/order-tracker/README.md): five sources, explicit identifier mapping,
  required contributions, courier priority, progress and receipt-age freshness.
- [Sports](demos/live-sports/README.md): corrected and first-reported facts, derived
  scores, independent bookmaker updates and bounded fact retirement.

The [Order acceptance record](docs/verification/2026-11-12-order-acceptance.md) and
[Sports acceptance record](docs/verification/2026-11-13-sports-acceptance.md) collect
behavioural checks, recovery, fresh setup and desktop/phone-width evidence.
See the [cross-domain comparison](docs/sports-developer-value.md) and
[capability-to-demo mapping](docs/design/strategy-delivery.md#capability-to-demo-coverage)
for what these applications demonstrate and their limits.

## Configuration authoring

Optional [local configuration templates](zooglass/docs/configuration-authoring.md)
reduce repeated settings while keeping update modes explicit. Offline check, explain
and expand commands use production validation and emit ordinary runtime JSON.
Finite qualification covers complete configuration equality and real-service SQLite
restart, including rejection of an incompatible template change without losing state.

## Delivered timeline verification

- **Deterministic timeline simulation — bounded integration delivered.** The bounded
  [timeline capability](workbench/docs/timeline-guide.md) implements controlled time,
  real production runtime execution, exact replay and portable evidence. Qualified
  [memory](workbench/docs/timeline-memory-qualification.md),
  [SQLite](workbench/docs/timeline-sqlite-qualification.md),
  [Fleet](workbench/docs/timeline-fleet-qualification.md),
  [Order](workbench/docs/timeline-order-qualification.md) and
  [Sports](workbench/docs/timeline-sports-qualification.md) profiles retain their
  explicit limits. [POC acceptance checks](workbench/docs/timeline-acceptance.md)
  are complete. [PR #172](https://github.com/sproates/zooglass/pull/172) delivers
  that capability alongside the live demos with [integration qualification](workbench/docs/timeline-integration-results.md).
  The [configuration expansion](docs/design/timeline-configuration-expansion.md),
  delivered in [PR #179](https://github.com/sproates/zooglass/pull/179), adds one
  reusable memory/static-view family and five explicit legacy conversions. [Configuration admission](workbench/docs/timeline-static-admission.md) and
  [V3 conversion/execution](workbench/docs/timeline-conversion.md) are implemented
  on main, with [six authored fixtures](workbench/scenarios/timeline-static/README.md)
  and a passing [fixed qualification](workbench/docs/timeline-static-qualification.md).
  [Static-view recovery](workbench/docs/timeline-static-recovery.md), implemented
  in [PR #189](https://github.com/sproates/zooglass/pull/189), combines reusable
  configurations with memory or SQLite restart and explicit retries. Its
  [28-execution qualification](workbench/docs/timeline-recovery-qualification.md)
  passes and is delivered in [PR #190](https://github.com/sproates/zooglass/pull/190).
  Ordinary socket/browser checks and
  the [bounded completion contract](workbench/docs/timeline-completion.md) remain distinct.
- **Event explanations.** [Production publication decisions](zooglass/docs/publication-decisions.md) are delivered. The [V5 evidence and offline report](workbench/docs/timeline-explanations.md) are delivered in [PR #194](https://github.com/sproates/zooglass/pull/194). The [fixed 12-execution qualification](workbench/docs/timeline-explanation-qualification.md) passes, including a production reason mutant and independently audited retained evidence. Coverage remains the static arrival/latest/history family.

## Operational logging

[Operational logging](zooglass/docs/operational-logging.md) is delivered through
[PR #208](https://github.com/sproates/zooglass/pull/208) and
[PR #209](https://github.com/sproates/zooglass/pull/209). Lifecycle, storage,
processing, delivery and access records use safe structured fields and bounded
repetition. Per-event explanations remain a separate capability.

## Further direction

The [first high-availability design](docs/design/clustering-high-availability.md)
is accepted. It specifies one active ZooGlass instance and one takeover candidate
with PostgreSQL authority, a limited static-view profile and explicit client
recovery. Storage, ownership, [service transport and a Node client](zooglass/docs/ha-service.md)
are implemented with a [real-process fault harness](workbench/docs/ha-fault-harness.md).
The [finite direct/proxy qualification](workbench/docs/ha-qualification.md) passed
all 28 executions and both negative controls; the [operator guide](zooglass/docs/ha-operations.md)
sets out deployment and recovery. [PR #216](https://github.com/sproates/zooglass/pull/216)
delivers the complete integration on main. Horizontal scaling and database failover remain outside this profile.

These are planned directions, not delivered capabilities, and have no scheduled
delivery date:

- **Server-Sent Events (SSE).** Add SSE delivery for live views, with explicit snapshot, reconnect, slow-client and access behaviour consistent with the client-recovery contract.

- **Standalone downstream delivery.** Explore delivering every change to a remote worker.
  The durable reader currently runs inside an embedded Java application.
- **New demo scenarios.** Build on vehicles, orders and sports with scenarios that show a different problem ZooGlass solves and what the application developer gains.
- **Reusable front-end components.** Investigate which parts of the demos would be useful in applications that provide their own UI.
- **Real data sources.** Investigate which independently operated sources to support first and whether their integration code would make a useful adapter.
- **Performance measurement and optimisation.** The accepted [single-instance baseline](docs/design/single-instance-performance.md) defines a finite measurement campaign before clustering work. A [scoped 100/s memory/SQLite result](workbench/docs/performance-baseline-20261125.md) is documented with raw evidence and independent audit; the [coverage report](workbench/docs/performance-coverage-20261128.md) distinguishes the finished campaign schedule from the wider matrix that remains unqualified. Further measurement should answer a concrete workload question. SQLite optimisation and alternative storage backends are separate decisions; the tested persistence configuration is not a universal ZooGlass throughput ceiling. Measure clustered scaling when that capability exists; current correctness tests are not throughput or latency benchmarks.
- **Multicore execution.** The accepted [multicore design](docs/design/multicore-execution.md)
  targets one workload processing independent entities concurrently inside one
  runtime. A finite feasibility gate precedes implementation; memory/static
  admission and concurrent source connections bound the first proposed profile.
  The [first diagnostic](workbench/docs/multicore-feasibility-20261128.md) completed
  six attempts but was inconclusive. The accepted
  [measurement correction](workbench/docs/multicore-correction-20261128.md) also
  stopped at its headroom screening gate; the concurrency refactor remains gated.
  A subsequent [pipeline experiment](docs/design/multicore-pipeline-strategy.md)
  investigated bounded parallel live-frame encoding and a shorter ordered commit
  path. Its [accepted delivery contract](docs/design/multicore-delivery-contract.md)
  makes the additional pending-work limits and changed overload behaviour explicit.
  The completed [component experiment](https://github.com/sproates/zooglass/pull/221)
  found no qualifying worker configuration. The accepted
  [copy-reduction design](docs/design/detached-output-projection.md) removes redundant
  public-output copying. Its synchronous implementation passed the
  [fixed component comparison](workbench/docs/projection-cost-20261129.md):
  balanced-history median elapsed time fell 10.98% and counted allocations fell
  19.72%. Latest-value results were mixed. Further parallelism work on this output
  path is stopped; the unsuccessful worker implementation remains unmerged.
  Entity preparation remains a separate, gated candidate. Neither multicore
  scaling nor end-to-end service throughput is established by this result. Broader HA profiles and distributing work across machines
  remain separate decisions.

Broader replay, query and distributed-storage
capabilities can be considered separately as concrete needs emerge; they are not
part of the current delivery sequence.

## Background and progress

The runtime already provides entity-scoped live views, configurable reconciliation,
source progress and freshness, fact corrections, SQLite recovery and access
enforcement, delivered through HTTP snapshots and WebSocket subscriptions.
The [capability delivery record](docs/verification/capability-delivery.md) links
current contracts and evidence; Workbench exercises real interfaces. The [delivery retrospective](docs/retrospectives/2026-10-30-prototype-delivery.md)
contains the detailed history and evidence.

The [product explanation](docs/what-is-zooglass.md) describes the ambition, and the
[developer-value comparison](docs/developer-value.md) examines the application work
ZooGlass removes. Follow [open PRs](https://github.com/sproates/zooglass/pulls)
and [merged changes](https://github.com/sproates/zooglass/pulls?q=is%3Apr+is%3Amerged)
for progress, or [CI runs](https://github.com/sproates/zooglass/actions) for check results.

## Integration guides and client support

The [browser client design](docs/design/integrations/browser-viewer.md) is
accepted. The experimental [browser module](clients/browser/README.md) covers
exact snapshots, bounded recovery for public views and clearing for protected
sessions. Order and Sports use it for their public views. The [qualification report](docs/verification/2026-12-23-browser-viewer.md)
covers Fleet recovery and three browser engines. The [release rehearsal](https://github.com/sproates/zooglass/pull/348)
checks packaged downloads against two service versions. Version 0.1.5 ships the first
[npm package](https://www.npmjs.com/package/@zooglass/browser) and
[static browser download](https://zooglass.io/documentation/0.1.5/service/browser-client/). The [direct WebSocket guide](zooglass/docs/service/browser.md)
remains available for applications implementing the protocol themselves.

The [category designs and support comparison](docs/design/integrations/support-priorities.md)
cover seven incoming system categories and three consumer roles. They are accepted
designs, not verified connectors. The first support delivery is a bounded
[Node publication client and durable-outbox example](docs/design/integrations/publication-client.md).
Its shared JSON/package foundation and publication API are delivered. The
[durable order outbox example](examples/order-outbox/README.md) is delivered in
PR #241, with process-crash recovery and protected-service checks.

The [Kafka and RabbitMQ upstream adapter proposal](docs/design/integrations/kafka-and-rabbitmq-adapters.md)
is accepted in PR #242 and plans both sources feeding ZooGlass, with separate
offset and acknowledgement
contracts, recovery proofs and guides. The [Kafka local recovery profile](adapters/kafka/README.md)
merged in PR #245; TLS/SCRAM security-refusal and checkpoint-recovery evidence
followed in PR #246, and full-inventory blocked-delivery heap qualification in
PR #250. Checkpoint crash/lost-response recovery followed in PR #251, and coordinated
cold restoration in PR #252 and admission crash/target-refusal evidence in PR #253.
Identity and explicit-start continuity evidence followed in PR #254. PR #255 delivered
the [three-topic example](examples/kafka-orders/README.md), independent walkthrough
and patched dependency qualification, completing bounded Kafka acceptance. Broker HA and arbitrary multi-source restoration remain outside scope.
The [RabbitMQ client qualification](docs/design/integrations/rabbitmq-client-qualification.md)
is accepted in PR #256; the mapping/journal foundation merged in PR #257. The
[RabbitMQ consumer](adapters/rabbitmq/README.md) and its real-service, broker and
resource qualification merged in PR #258. PR #259 delivered the
[mixed-source example and support matrix](examples/mixed-orders/README.md), completing
acceptance for the documented bounded upstream profiles. Downstream
adapters and new runtime output storage are excluded. Public package release is
an independent decision.

[Kafka client qualification](docs/design/integrations/kafka-client-qualification.md)
selected the official Java client in PR #243 after finite local API checks.
The [Java publication boundary](clients/java/README.md) merged in PR #244. The first Kafka journal/consumer proof covers an observed runtime
commit followed by adapter process death, held field rejection and checkpoint-reset
refusal. Later evidence through PR #255 closes the bounded Kafka acceptance programme.

## Embedded JVM runtime

The [embedded library design](docs/design/embedded-jvm-runtime.md), accepted in PR #279, describes running
ZooGlass inside an existing Java application, using the same reconciliation code
as the service. The first profile is Java 25, one trusted owner, memory or local
SQLite and static configuration. PR #280 delivered the audited artifact and isolated
consumer proof; PR #281 delivered publish/read and owned lifecycle handling.
PR #282 delivered bounded pull subscriptions. PR #283 delivered the [order/payment walkthrough](examples/embedded-orders/README.md)
and [finite qualification report](zooglass/embedded/qualification.md), including
service parity and freshness recovery. The initial profile is complete and included
in embedded 0.1.0. Standalone deployment remains supported.

The accepted [progress-control extension](docs/design/embedded-progress-controls.md)
defines tracked sources through a public Java control API. Its two implementation
slices cover shared semantics and finite consumer/recovery qualification.
PR #284 accepted the design; PR #285 delivered the API. The final
[progress walkthrough](examples/embedded-progress/README.md) and finite qualification
were delivered in PR #286 and are included in embedded 0.1.0. The qualified profile
remains bounded by the documented limits.

The accepted [facts and retirement extension](docs/design/embedded-fact-controls.md)
adds fact-profile admission and a public retirement control. Three implementation
slices cover core contracts, recovery/interactions and consumer qualification.
PR #287 accepted the design; PR #288 delivered the core API. PR #289 delivered recovery/interactions qualification, including embedded
before/after-commit process-death cases. The final
[fact walkthrough](examples/embedded-facts/README.md), separate-process recovery and
actual-service parity qualification were delivered in PR #290.

The [accepted embedded release design](docs/design/embedded-release.md) describes Maven
Central distribution, compatibility checks and an explicitly approved publication
process. PR #291 accepted the design; PRs #292 and #293 delivered candidate packaging
and compatibility qualification. The current [0.1.6 release](https://github.com/sproates/zooglass/releases/tag/v0.1.6)
is published to Maven Central as `io.zooglass:zooglass-embedded:0.1.6`, together with
the standalone service. The [coordinated publication procedure](zooglass/releases/README.md)
covers the service, Java library and browser client.

Version 0.1.6 introduced the [durable reader](zooglass/embedded/durable-output.md)
for one consumer and one fixed SQLite view. The
[fulfilment example](examples/embedded-fulfilment/README.md) and its
[recovery and cost checks](examples/embedded-fulfilment/qualification.md)
show how to recover across worker crashes.

## Dynamic embedded view registration

[Dynamic view registration](docs/design/embedded-view-registration.md) was accepted in PR #305: add definitions against existing sources, with explicit conflict, retry,
SQLite recovery and subscription behaviour. Preparation was delivered in PR #306; the public API was delivered in PR #307.
[Consumer/recovery qualification evidence](zooglass/embedded/registration-qualification.md)
is recorded in PR #308. Embedded 0.1.3 publishes this API with verified public
consumer and compatibility evidence. The [application walkthrough](examples/embedded-registration/README.md)
shows registration and SQLite recovery using retained configuration and intent.

## Coordinated releases and versioned documentation

[ZooGlass 0.1.4](https://github.com/sproates/zooglass/releases/tag/v0.1.4) is the first
coordinated release: the standalone service on GitHub and embedded Java library on
Maven Central share one version and source revision. The service ZIP includes the
executable JAR, runnable memory/SQLite examples, operating instructions and notices.
Historical 0.1.0–0.1.3 releases remain embedded-only.

The [versioned documentation](https://zooglass.io/documentation/) brings together
service installation, operations and integration guides, embedded application and
configuration guides, and hosted Javadoc. Immutable documentation bundles retain
their source and artifact identities; deployment and latest promotion are separate,
verified steps. The [release procedure](zooglass/releases/README.md) describes these
gates, recovery and rollback. The [finite coverage table](zooglass/releases/coverage.md)
records the qualified profiles and their limits.

[Release automation](docs/design/release-automation.md) has an accepted design to let a
maintainer approve one verified candidate in chat and leave publication, consumer
checks and promotion of the defaults to a resumable workflow.
The [rehearsals](zooglass/releases/readiness.md) cover offline recovery and a harmless hosted dispatch.
Hosted enforcement and unattended publication still need qualification.

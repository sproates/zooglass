# ZooGlass source map

This guide explains how the current Java prototype fits together. Start with the
endpoint you are interested in, then follow the labelled dependencies to the
classes that own state and delivery.

Each rectangular box is a source file under `src/main/java/io/zooglass/`, unless
labelled otherwise. Solid arrows point from a caller to the class it uses.
Dotted arrows indicate framework wiring or data types, as labelled. Rounded
boxes represent external framework machinery. These are static relationships,
not a timeline of a request or a deployment diagram. Framework and library
dependencies are omitted except where needed to explain startup.

## Embedded application entry point

Applications use the `embedded/` namespace for immutable values and ordinary Java
calls. Profile validation runs before resources open. The owner serialises calls,
background expiry and state transitions on the same coordinator monitor; timer
termination is joined outside that monitor. No network service is started.
Subscriptions queue immutable public snapshots; application threads pull them
without acquiring the coordinator monitor. Terminal handles release their slots
and listeners while preserving the coordinator-to-queue lock order.

```mermaid
flowchart LR
  example["examples/embedded-orders/src/main/java/example/EmbeddedOrders.java (repository root)"] -->|ordinary application owns runtime and subscriptions| api["embedded/EmbeddedRuntime.java"]
  progressExample["examples/embedded-progress/src/main/java/example/EmbeddedProgress.java (repository root)"] -->|source controls and separate-process recovery| api
  factExample["examples/embedded-facts/src/main/java/example/EmbeddedFacts.java (repository root)"] -->|fact corrections, retirement and recovery| api
  registrationExample["examples/embedded-registration/src/main/java/example/EmbeddedRegistration.java (repository root)"] -->|add views and recover pending configuration| api
  worker["examples/embedded-fulfilment/src/main/java/example/Fulfilment.java (repository root)"] -->|create or reopen| api
  worker -->|read head and acknowledge after commit| feed
  worker -->|commit snapshot and review together| inbox["example/Inbox.java (same application)"]
  inbox -->|separate transaction| destination("fulfilment.sqlite")
  api -->|delegates owned lifecycle| owner["runtime/EmbeddedRuntimeOwner.java"]
  api -->|opt-in durable feed| feed["embedded/EmbeddedOutput.java"]
  feed -->|peek, acknowledge and inspect| owner
  owner -->|safe registration diagnostics over shared view grammar| viewInput["runtime/EmbeddedViewDefinition.java"]
  viewInput -->|context-aware strict decoder| configuration["runtime/RuntimeConfiguration.java"]
  owner -->|validates before startup| profile["runtime/EmbeddedProfile.java"]
  profile -->|uses shared decoder and validator| inspection["runtime/ConfigurationInspection.java"]
  owner -->|publishes, applies controls and projects under one monitor| core["runtime/ViewCoordinator.java"]
  owner -->|strict control envelopes| control["runtime/ProgressControl.java + FactRetirement.java"]
  owner -->|detaches immutable results| values["runtime/EmbeddedValues.java"]
  values -->|public receipt and JSON envelope| results["embedded/PublicationReceipt.java + ProgressReceipt.java + FactRetirementReceipt.java + EmbeddedSnapshot.java"]
  owner -->|lazily acquires and joins freshness worker| alarms["runtime/SystemAlarmScheduler.java"]
  core -->|validates before installation under the same monitor| registration["runtime/ViewRegistration.java"]
  owner -->|atomic baseline and registration| subscriptions["runtime/EmbeddedSubscriptions.java"]
  subscriptions -->|projects matching updates| core
  subscriptions -->|implements bounded FIFO and terminal reasons| handle["embedded/EmbeddedSubscription.java"]
```

`ViewRegistration` separates expected invalid/conflict outcomes from installation
failures. The coordinator consumes its admission result without releasing its monitor.
The owner's lazy alarm holder retains startup readiness and shutdown ownership even
when the first timed view is added later. The public registration method uses this same path; expected validation refusals stay
distinct from failures that terminate the owner. `ViewRegistrationResult` exposes
registered, unchanged and conflict outcomes without leaking internal configuration types.

The [embedded guide](../embedded/README.md) documents supported calls, failure
handling and prepared-artifact checks. The explicit class allowlist preserves
byte parity with the service; it does not turn internal classes into public API.

## Embedded release preparation

Release preparation is an explicit build operation. Runtime tests and candidate
verification consume its retained artifacts; none of these paths signs or uploads.
All paths below are relative to `zooglass/`.

```mermaid
flowchart TD
  driver["embedded/prepare_release.py"] -->|two serial clean builds and source provenance| builds["pom.xml service + runtime classifier"]
  driver -->|prepare each independent consumer| proof["embedded/prepare.py"]
  proof -->|resolve version and standalone POM| coordinates["embedded/coordinates.py + pom.xml"]
  proof -->|class and dependency boundary| audit["embedded/artifact.py + classes.txt"]
  driver -->|assemble and compare retained candidates| release["embedded/release.py"]
  release -->|check production bytes and sources| audit
  release -->|generate public API documentation| apiDocs["src/main/java/io/zooglass/embedded/*.java"]
  release -->|deterministic payload entries| zip["embedded/archives.py"]
  proof -->|same binary bytes before Maven resolution| zip
  checks["embedded/test_release.py + verify.py"] -->|inspect retained payloads and run prepared consumers| release
```

The [candidate guide](../embedded/release.md) distinguishes unsigned packaging from
compatibility qualification and publication. The source archive includes required
implementation sources; only the embedded API is documented as supported.

## Embedded compatibility evidence

The baseline owns its original consumer and closed store. New candidates retain
current-source verification; importing a pinned baseline never relabels its commit.
All paths below are relative to `zooglass/`.

```mermaid
flowchart LR
  prep["embedded/prepare_compatibility.py"] -->|freeze and compile| probe["embedded/compatibility/CompatibilityProbe.java"]
  tests["embedded/test_compatibility.py"] -->|negative controls| check["embedded/compatibility.py"]
  check -->|validate pins| manifest["embedded/compatibility_manifest.py"]
  check -->|classify exact registration addition| registration["embedded/registration_compatibility.py"]
  check -->|classify output methods and records| outputPolicy["embedded/output_compatibility.py"]
  outputPolicy -->|exact additions| signatures["embedded/output-api.json"]
  outputPolicy -->|pinned predecessor| predecessor["embedded/coordinated-baselines/0.1.4.json"]
  registration -->|pin narrowly approved API delta| published["embedded/releases/0.1.2.json"]
  check -->|recognise published pin and source| recognition["embedded/published_baselines.py"]
  recognition -->|read committed release identities| records["embedded/releases/*.json"]
  check -->|check source and payload| candidate["embedded/release.py"]
  check -->|run bytecode on store copies| probe
```

The [compatibility guide](../embedded/compatibility.md) distinguishes a verified
published baseline from self-baseline and unrecognised candidate comparisons.
The registration and output classifiers each permit a single reviewed transition.
Separate consumer classpaths, exact dependency bytes and directional SQLite checks
remain mandatory.

## Coordinated release qualification

Preparation builds the service and library together. Qualification consumes those
artifacts and the published predecessor without building or downloading. A passed
local report retains the remaining operational, signing and publication gates.
All paths below are relative to `zooglass/`.

```mermaid
flowchart TD
  prep["releases/prepare_candidate.py"] -->|reuse two clean builds| builds["embedded/prepare_release.py"]
  prep -->|bind service and embedded bytes| candidate["releases/candidate.py"]
  prep -->|package examples and notices| distribution["releases/distribution.py + notices.py"]
  baseline["releases/prepare_qualification.py"] -->|require published predecessor| policy["releases/published_baseline.py"]
  baseline -->|import pinned baseline and compile consumer| compatibilityPrep["embedded/prepare_compatibility.py"]
  qualification["releases/qualification.py"] -->|verify frozen inputs| candidate
  qualification -->|recheck prepared class and API files| manifest["embedded/compatibility_manifest.py"]
  qualification -->|require published predecessor| policy
  qualification -->|run binary and source consumers| compatibility["embedded/compatibility.py"]
  qualification -->|exercise extracted service| checks["releases/service_checks.py"]
  checks -->|verify distribution before and after checks| distribution
```

The [qualification guide](../releases/README.md#qualify-against-a-published-predecessor)
explains the pinned inputs, retained report and remaining release gates.

## Selected operational release checks

Operational preparation extracts the verified distribution JAR. The runner uses
that exact artifact for protected access, PostgreSQL client interoperability and
orderly HA handover, retaining a partial report with explicit remaining gates.
It does not rebuild Java or publish fixture secrets.

```mermaid
flowchart TD
  inputs["releases/operational_inputs.py"] -->|verify and extract executable| distribution["releases/distribution.py"]
  runner["releases/operational.py"] -->|verify pins and harness identity| inputs
  runner -->|TLS and policy access checks| protected["workbench/test/release/protected-service.test.ts"]
  runner -->|owned PostgreSQL fixture and explicit JAR| postgres["scripts/test-postgresql.py"]
  postgres -->|real client protocol| client["workbench/test/ha-service/client.test.ts"]
  runner -->|case 2 and retained observations| ha["workbench/src/ha-cases/run.ts"]
  runner -->|restore owned database permissions and remove temporary files| cleanup["releases/operational_cleanup.py"]
  ha -->|verify original and executed-copy hashes| prepared["workbench/src/ha-cases/prepared.ts"]
```

## Release example admission

The two-example runner reuses extracted operational inputs and runs real browser
and mixed adapter scenarios. Reports bind the prepared browser, adapter manifests,
fixture scripts, candidate hashes and checked test outcomes.

```mermaid
flowchart TD
  examples["releases/example_qualification.py"] -->|verify extracted candidate| inputs["releases/operational_inputs.py"]
  examples -->|pin browser and prepared adapters| harness["releases/example_inputs.py"]
  examples -->|bounded commands and retained logs| command["releases/operational.py"]
  examples -->|protected SQLite and broker recovery| mixed["workbench/test/adapters/mixed-orders.test.ts"]
  examples -->|real page baseline and live updates| browser["workbench/test/release/order-browser.test.ts"]
```

## HA candidate admission

The candidate HA runner reuses the fourteen authored scenarios and checks their
complete retained evidence. Candidate-specific agent preparation instruments the
reviewed classes from that same executable; the scenario runner never builds Java.

```mermaid
flowchart TD
  runner["releases/ha_qualification.py"] -->|verify extracted candidate| inputs["releases/operational_inputs.py"]
  runner -->|fourteen unchanged scenarios| ha["workbench/src/ha-cases/run.ts"]
  runner -->|validate manifest, observations and cleanup records| evidence["releases/ha_evidence.py"]
  runner -->|remove only owned fixture data| cleanup["releases/operational_cleanup.py"]
  ha -->|verify candidate and prepared agent| prepared["workbench/src/ha-cases/prepared.ts"]
  prepared -->|verification only| agent["scripts/prepare-ha-fault-agent.py"]
```

## Signed combined package and recovery rehearsal

The package freezer consumes verified preparation and an existing signed Maven
bundle. Offline verification preserves the distinction between local qualification
and release readiness. Recovery coordination currently uses synthetic external
observations. The coordinated publication layer below uses actual evidence and
concrete Central/GitHub adapters; website deployment remains separate work. Paths are
relative to `zooglass/`.

```mermaid
flowchart TD
  prepare["releases/prepare_package_rehearsal.py"] -->|disposable key and existing Maven signing| embedded["embedded/release_bundle.py"]
  prepare -->|freeze qualified distributions| package["releases/signed_package.py"]
  package -->|check original local evidence| qualification["releases/qualification.py"]
  package -->|preserve and verify signed Maven bundle| embedded
  package -->|sign outer manifest and service checksums| signatures["releases/package_signatures.py"]
  signatures -->|reuse primary-key policy and bounded GPG| embedded
  rehearsal["releases/coordination.py"] -->|injected verifier rechecks immutable identity| package
  recovery["releases/browser_recovery.py"] -->|journal and ordered promotion| rehearsal
  recovery -->|signed browser transfer| browser["releases/browser_candidate.py"]
  scenarios["releases/test_browser_recovery.py"] -->|registry readback and interrupted writes| recovery
  scenarios -->|offline install from observed bytes| consumer["clients/browser/release/consumer.py"]
  tests["releases/test_coordination.py"] -->|synthetic external observations and crash controls| rehearsal
```

## Offline configuration inspection

The application dispatches `config` commands before Spring starts. Inspection uses
production decoding and validation without constructing a coordinator or storage.
The explanation module presents effective policies and identifies defaults from the
original declarations; it does not select strategies independently.

```mermaid
flowchart LR
  app["ZooGlassApplication.java"] -->|dispatches before Spring| cli["config/ConfigurationCommand.java"]
  cli -->|validates read-only input| inspect["runtime/ConfigurationInspection.java"]
  inspect -->|uses strict decoder| config["runtime/RuntimeConfiguration.java"]
  config -->|checks references and strategies| validation["runtime/ConfigurationValidation.java"]
  cli -->|resolves explicit authored format| authored["config/ConfigurationAuthoring.java"]
  cli -->|bounds expansion and writes new output| output["config/ExpansionOutput.java"]
  output -->|serialises resolved fields| authored
  cli -->|presents decoded settings and defaults| explain["config/ConfigurationExplanation.java"]
```

See [offline inspection](configuration-inspection.md) for commands and report fields.

## Access policy decisions

The `access/` modules implement policy decisions without depending on the view
coordinator. Admission, active WebSocket delivery and HTTP chunk release use these
primitives. `AccessGrant` contains process-local evidence, never durable state.

```mermaid
flowchart TB
  selection["access/AccessStrategySelection.java"] -->|selects open access| open["access/OpenDemoAccess.java"]
  selection -->|selects application policy| policy["access/ApplicationPolicyAccess.java"]
  selection -->|uses validated settings| settings["access/PolicySettings.java"]
  policy -->|starts deadline before call| grant["access/AccessGrant.java"]
  policy -->|asks for a fresh decision| client["access/HttpsPolicyClient.java"]
  client -->|encodes request and validates reply| json["access/PolicyJson.java"]
  client -->|caps incoming bytes| body["access/LimitedPolicyBody.java"]
  json -->|reads selected opaque credential| credential["access/ViewerCredential.java"]
```

`ViewerAccess` defines only these access decisions. `AccessDecision`, `PolicyReply`
and `ViewResource` carry their results and resource identity; `PolicyClient`
is the I/O boundary used by the application strategy. See the
[policy protocol](access-policy.md) for settings, credentials and failure outcomes.

## Viewer admission

`AdmissionAccess` owns common credential/decision checks. `ProtectedSettings`
validates the complete startup configuration.
The protected viewer listener accepts only view reads and subscriptions.
Operators use a distinct loopback connector and credential.
Policy I/O happens outside the coordinator monitor.

```mermaid
flowchart TB
  endpoints["runtime/RuntimeEndpoints.java"] -->|reads via| delivery["delivery/HttpSnapshotDelivery.java"]
  delivery -->|authorises before lookup| reads["access/SnapshotAdmission.java"]
  endpoints -->|registers upgrade checks| handshake["access/ViewerHandshake.java"]
  filter["access/ViewerBoundaryFilter.java"] -->|checks transport and credentials| access["access/AdmissionAccess.java"]
  handlers["access/ViewerHandlerBoundary.java"] -->|permits only viewer handlers after routing| endpoints
  reads -->|decides exact resource| access
  handshake -->|authenticates before upgrade| access
  sockets["delivery/SnapshotSubscriptions.java"] -->|decides each subscription| access
  access -->|calls selected strategy| strategy["access/ViewerAccess.java"]
  reads -->|looks up only after allow| coordinator["runtime/ViewCoordinator.java"]
  sockets -->|admits baseline or invalidates socket| broadcaster["delivery/SnapshotBroadcaster.java"]
```

## Protected deployment

The connector valve marks operator requests using connector identity. The filter
checks the separate operator token and permits only source, registration and
health routes. Forwarded ports and hosts cannot select the operator role.

```mermaid
flowchart TB
  settings["access/ProtectedSettings.java"] -->|validates policy connection| policy["access/PolicySettings.java"]
  admission["access/AdmissionAccess.java"] -->|reads validated deployment| settings
  operator["access/OperatorAccess.java"] -->|reads operator configuration| settings
  listener["access/OperatorListener.java"] -->|binds loopback connector and marks requests| operator
  filter["access/ViewerBoundaryFilter.java"] -->|checks operator listener, token and routes| operator
  filter -->|checks viewer credentials and TLS| admission
  endpoints["runtime/RuntimeEndpoints.java"] -->|guards view registration| operator
```

## Active subscription grants

`SnapshotBroadcaster` owns the grant registry and renewal service only for protected
connections. Its close operation stops renewal work. Policy I/O and access-loss
callbacks run outside the registry monitor; publication never waits for a policy
reply. The writer checks the same registry at final handoff.

```mermaid
flowchart TB
  broadcaster["delivery/SnapshotBroadcaster.java"] -->|registers, admits and removes grants| registry["access/ActiveViewGrants.java"]
  broadcaster -->|starts and stops renewal service| renewals["access/GrantRenewals.java"]
  renewals -->|sweeps expiry and runs bounded renewal work| registry
  registry -->|requests a fresh scoped decision| admission["access/AdmissionAccess.java"]
  registry -->|checks expiry and renewal timing| grant["access/AccessGrant.java"]
```

The registry invalidates grants first. Its access-loss callback dispatches cleanup
on the broadcaster's virtual-thread executor, which removes delivery memberships
and queued frames before requesting closure. Waiting for the coordinator therefore
does not block the expiry timer or policy workers. Each replacement has a distinct generation,
so a delayed reply cannot update or invalidate its successor.

## Protected socket release

A queued `OutboundQueue.Frame` shares its payload but holds a lease for its own
recipient and subscription generation. Superseded waiting frames are pruned before
new admission. The lease is also checked after `take`, so replacement, unsubscribe
or expiry cannot be bypassed by a frame already held by the writer.

```mermaid
flowchart TB
  broadcaster["delivery/SnapshotBroadcaster.java"] -->|captures generation leases| grants["access/ActiveViewGrants.java"]
  broadcaster -->|queues scoped frames| writer["delivery/OutboundWriter.java"]
  writer -->|takes and prunes frames| queue["delivery/OutboundQueue.java"]
  writer -->|protected submission| transport["delivery/AuthorisedSocketTransport.java"]
  transport -->|orders grant check and submission with invalidation| grants
  transport -->|submits text asynchronously| socket("Jakarta WebSocket transport")
```

The adapter waits for completion outside grant and coordinator monitors. It does
not substitute the blocking Spring send when a native async transport is absent.
Open-demo writers retain their existing transport path.

## Protected HTTP release

`HttpSnapshotDelivery` preserves ordinary Spring responses in open-demo mode.
Protected reads require HTTP/1.1 before policy lookup, prepare JSON bytes, then
start an asynchronous servlet response. The writer checks readiness before each bounded, grant-checked submission. Its
short monitor also serialises timeout/error cleanup with those submissions.

```mermaid
flowchart TB
  delivery["delivery/HttpSnapshotDelivery.java"] -->|obtains authorised snapshot| admission["access/SnapshotAdmission.java"]
  delivery -->|starts bounded chunk delivery| writer["delivery/AuthorisedHttpWriter.java"]
  writer -->|checks original scoped deadline| grant["access/AccessGrant.java"]
  writer -->|submits only when ready| servlet("Servlet nonblocking output")
  delivery -->|requires native abort capability| abort["delivery/HttpTransportAbort.java"]
  abort -->|installs per-request abort action| tomcat("Tomcat context valve")
  writer -->|aborts partial response through supplied action| abort
```

An uncommitted expired response becomes an empty 503. Empty authorised results
are explicitly committed by a checked nonblocking flush before async completion.
A committed response is aborted without a normal completion marker. HTTP grants are not renewed; snapshot
bytes are released on completion, error or timeout. No policy or network wait
holds the coordinator or a shared grant registry.

## Durable tenant ownership

`StoreTenant` verifies ownership before recovery. The offline adoption command
uses the same connection settings and row validation without starting Spring.
Protected startup supplies the configured tenant to the runtime and durable store.

```mermaid
flowchart LR
  app["ZooGlassApplication.java"] -->|dispatches adopt-store before server startup| adopt["runtime/StoreAdoption.java"]
  adopt -->|opens existing file exclusively| connection["runtime/SqliteConnection.java"]
  adopt -->|validates then binds tenant| tenant["runtime/StoreTenant.java"]
  adopt -->|validates stored configuration and state| rows["runtime/SqliteStateRows.java"]
  state["runtime/SqliteState.java"] -->|opens runtime connection| connection
  state -->|checks owner before restoring| tenant
  state -->|restores and persists state| rows
  rows -->|preserves ownership across schema upgrades| tenant
```

## Revise and retire facts

The `strategy/fact/` modules own revision and projection decisions. Their state is
retained per field in the store. `FactOrigins` checks birth/type ownership from
those bounded records; it does not own a second mutable ledger.

```mermaid
flowchart TB
  view["runtime/BoundView.java"] -->|reads field settings| config["runtime/RuntimeConfiguration.java"]
  view -->|binds selected policies| bound["runtime/BoundFactField.java"]
  bound -->|selects revision policy| selection["strategy/fact/FactRevisionSelection.java"]
  selection -->|firstFact| first["strategy/fact/FirstFact.java"]
  selection -->|latestFactRevision| latest["strategy/fact/LatestFactRevision.java"]
  bound -->|binds configured projection| projection["strategy/fact/FactProjectionSelection.java"]
  projection -->|activeFacts| active["strategy/fact/ActiveFacts.java"]
  projection -->|sumActiveFacts and property| sum["strategy/fact/SumActiveFacts.java"]
  bound -->|validates input and projects retained records| contract["strategy/fact/FactProjection.java"]
  active -.->|implements| contract
  sum -.->|implements| contract
```

```mermaid
flowchart TB
  events["runtime/EventIngress.java"] -->|publication and fact metadata| coordinator["runtime/ViewCoordinator.java"]
  ingress["runtime/FactRetirementIngress.java"] -->|validated control| coordinator
  coordinator -->|checks birth and type before routing| origins["runtime/FactOrigins.java"]
  coordinator -->|stages retirement| retire["runtime/FactRetirementTransitions.java"]
  retire -->|updates named fields atomically| view["runtime/BoundView.java"]
  coordinator -->|stages source targets| transitions["runtime/ViewTransitions.java"]
  transitions -->|evaluates matching fields| view
  view -->|revision and projection| field["runtime/BoundFactField.java"]
  field -->|returns detached records| state["runtime/FactState.java"]
  recovery["runtime/RecoveryValidation.java"] -->|validates records and projections| facts["runtime/FactRecovery.java"]
```

`FactEnvelope` separates publication identity from fact identity; `FactRecord`
retains the highest accepted revision and tombstone content. `FactRetirement`
parses floor controls and `FactRetirementOutcome` describes their results.
`StateImage.StoredView` owns the per-field records. `ViewStatus` exposes bounded
collection counts and floors. Existing `StateStore`/`SqliteStateRows` commit that
state with receipts, projections, source progress and clock metadata.

## Age a selected contribution

```mermaid
flowchart LR
  config["RuntimeConfiguration.java"] -->|binds field policy| select["FreshnessStrategySelection.java"]
  select -->|default| unspecified["UnspecifiedFreshness.java"]
  select -->|threshold| age["ReceiptAgeFreshness.java"]
  bound["BoundView.java"] -->|stamps changed source candidates| policy["FreshnessStrategy.java"]
  age -.->|implements| policy
  unspecified -.->|implements| policy
  candidate["SelectedContribution.java"] -->|retains| receipt["ReceiptAge.java"]
  runtime["ViewCoordinator.java"] -->|serialises expiry with source commits| timing["FreshnessRuntime.java"]
  timing -->|indexes selected fields in stable expiry order| queue["FreshnessDeadlines.java"]
  timing -->|owns deferred wakeups| alarms["AlarmScheduler.java"]
  production["SystemAlarmScheduler.java"] -.->|production driver| alarms
  runtime -->|creates driver when freshness is first configured| production
  runtime -->|samples wall and elapsed time| clock["ReceiptClock.java"]
  timing -->|marks retained receipts on a backwards clock step| rollback["ClockRollback.java"]
  timing -->|rebases stored ages| policy
```

The coordinator accepts a receipt clock and an alarm-driver factory internally.
Ordinary service construction uses the system clock and a daemon scheduler; tests
can dispatch expiry explicitly without snapshot polling. The driver is created
only when receipt-age freshness is configured, including dynamic view registration,
and closed with the runtime. Due fields are enumerated by deadline, view, entity
and field before transitions and notifications. This seam is not yet a complete
deterministic simulator.

## Decide when to publish an entity

```mermaid
flowchart LR
  config["RuntimeConfiguration.java"] -->|binds view policy| select["PublicationStrategySelection.java"]
  select -->|default| partial["PublishPartial.java"]
  select -->|required field names and capacity| gate["RequireContributions.java"]
  bound["BoundView.java"] -->|checks field presence before exposing values| policy["PublicationStrategy.java"]
  status["ViewStatus.java"] -->|asks which required fields are absent| policy
  partial -.->|implements| policy
  gate -.->|implements| policy
```

## Operational logging

The service owns a typed recorder; ordinary runtime and controlled-host constructors
keep a no-op recorder. Operational fields and suppression do not enter state,
receipts or replay identities. Storage loss is signalled once and emitted outside
the coordinator monitor. Ingress records distinguish processing from sending its
receipt. Viewer failures use a finite catalogue; callbacks under runtime locks
hand off bounded signals before any appender is called.

```mermaid
flowchart LR
  application["ZooGlassApplication.java"] -->|registers startup/readiness/closing listener| lifecycle["logging/ServiceLifecycle.java"]
  lifecycle -->|owns service recorder and lifecycle events| log["logging/OperationalLog.java"]
  log -->|fixed fields and bounded repetition| sink["SLF4J / Boot console output"]
  ingress["runtime/EventIngress.java / ProgressIngress.java / FactRetirementIngress.java"] -->|records parsing, processing and receipt-send failures| receipts["runtime/IngressReceipts.java"]
  receipts -->|safe operational signal| log
  state["runtime/SqliteState.java"] -->|one terminal availability signal| log
  state -->|typed restart-required failure| unavailable["runtime/StorageUnavailable.java"]
  unavailable -->|prevents duplicate ingress error| receipts
  state -->|typed cleanup failure| closeFailure["runtime/StorageCloseFailure.java"]
  closeFailure -->|reported after leaving runtime monitor| coordinator["runtime/ViewCoordinator.java"]
  coordinator -->|cleanup failure signal| log
  endpoints["runtime/RuntimeEndpoints.java"] -->|registration parsing/validation rejection| log
  log -->|same process identity and sink| viewer["logging/ViewerLog.java"]
  subscriptions["delivery/SnapshotSubscriptions.java"] -->|request failures| viewer
  subscriptions -->|actual connection callbacks| references["delivery/ViewerConnections.java"]
  references -->|locally generated reference and fixed close category| viewer
  access["access/AdmissionAccess.java / ActiveViewGrants.java"] -->|admission and current renewal outcomes| viewer
  delivery["delivery/SnapshotBroadcaster.java / SocketDeliveryDriver.java"] -->|delivery failures and close requests| viewer
  coordinator -->|listener failure| viewer
  viewer -->|under-lock signals only| deferred["logging/DeferredViewerEvents.java"]
  deferred -->|bounded worker emission outside runtime monitors| viewer
  viewer -->|fixed fields and bounded repetition| sink
```

See the [operator guide](operational-logging.md) for event meanings and the explicit
boundary between ZooGlass records and framework/vendor logging.

## Application, snapshots and delivery

`ZooGlassApplication` starts Spring and WebSocket support. `runtime/RuntimeEndpoints`
registers source/control sockets, HTTP snapshots and dynamic view registration.
`delivery/SnapshotSubscriptions` validates subscription requests;
`delivery/SnapshotBroadcaster` admits them under the coordinator monitor, encodes
detached public snapshots and queues the resulting frames. `api/ViewSnapshot` exposes selected values and separate
publication metadata without leaking retained storage envelopes. For standalone
WebSocket openings and updates, the coordinator projects directly from the pinned
installed image, copying emitted JSON once. Raw snapshot/listener APIs, HTTP,
explanations and HA keep their existing paths. Projection failures use the
broadcaster's delivery cleanup, never change an already committed receipt.

```mermaid
flowchart LR
  events["runtime/EventIngress"] --> coordinator["runtime/ViewCoordinator"]
  http["runtime/RuntimeEndpoints"] --> coordinator
  subscriptions["delivery/SnapshotSubscriptions"] --> broadcaster["delivery/SnapshotBroadcaster"]
  broadcaster -->|capture under same monitor| coordinator
  coordinator -->|one defensive public projection per interested listener| dto["api/ViewSnapshot"]
  dto -->|detached baseline or committed update| broadcaster
  broadcaster -->|prepare acknowledgement and baseline| recovery["delivery/FreshSnapshot"]
  recovery -->|baseline| update["delivery/ViewUpdate"]
  broadcaster -->|later revisions| update
  update -->|wrap already projected value| dto
  broadcaster --> index["delivery/SubscriptionIndex"]
  broadcaster -->|bounded queue per session| writer["delivery/OutboundWriter"]
  writer -->|admit and drain frames| queue["delivery/OutboundQueue"]
  queue -->|key for a waiting update| policy["delivery/SlowClientPolicy"]
  policy -->|keep each update| fifo["delivery/DisconnectOnOverflow"]
  policy -->|replace by generation| latest["delivery/CoalesceLatestState"]
  writer -->|deferred turns and handoff completion| driver["delivery/DeliveryDriver"]
  broadcaster -->|close and access-failure effects| driver
  native["delivery/SocketDeliveryDriver"] -.->|production implementation| driver
  native -->|outside coordinator monitor| socket["Client socket"]
  http --> dto
```

`OutboundWriter` selects one waiting frame per turn and owns it until the driver
reports completion or failure. Only waiting frames count towards the queue budget;
coalescing never replaces a frame already handed off. Stopping invalidates queued
turns and late completions. `SocketDeliveryDriver` runs turns on virtual threads,
uses the existing protected transport checks, and owns asynchronous session close.
The internal driver seam also permits explicit test turns and held handoffs without
blocking the coordinator. Subscription recipients retain admission order before
writer turns are scheduled; shutdown cancels writers in session registration order.
This is a delivery seam, not the complete simulator.

The coordinator owns state and installation. Delivery owns subscriptions and
writers, with no independent projection store. Registration uses
`RuntimeConfiguration` validation and updates the existing strategy bindings;
SQLite records the expanded configuration in its transaction. Stateless update
strategies remain in `strategy/update`, selected by `FieldStrategySelection`.

## Publication path

The `runtime/` package contains the single coordinator and its memory/SQLite
storage, plus [PostgreSQL ownership](postgresql-storage.md) for the explicit
[HA service profile](ha-service.md). Standalone serving
remains memory/SQLite. See the [publication guide](publications.md) for ordinary
configuration and wire examples.

Each box below is a file in
[`src/main/java/io/zooglass/runtime/`](../src/main/java/io/zooglass/runtime/), except the
shared update selector and the identity strategy files shown with their paths.

```mermaid
flowchart TB
  endpoints["RuntimeEndpoints.java<br/>HTTP snapshots and socket registration"]
  ingress["EventIngress.java<br/>Source messages and acknowledgements"]
  parser["PublicationJson.java<br/>Strict parsing and canonical comparison"]
  publication["Publication.java<br/>Envelope and stream key"]
  outcome["PublicationOutcome.java<br/>Structured source result"]
  coordinator["ViewCoordinator.java<br/>Admit, stage and install"]
  config["RuntimeConfiguration.java<br/>Decode startup definitions"]
  serviceFactory["ServiceRuntimeFactory.java<br/>Spring resources, settings and lifecycle"]
  serviceJson["ServiceJsonConfiguration.java<br/>HTTP JSON configuration"]
  serviceFactory -->|loads and validates| config
  serviceFactory -->|constructs and closes| coordinator
  serviceJson -->|uses shared wrapped output constraints| storedJson
  configValidation["ConfigurationValidation.java<br/>References and strategy compatibility"]
  bound["BoundView.java<br/>Bind resolvers, updates and selectors"]
  entitySelection["strategy/identity/EntityStrategySelection.java"]
  entityStrategy["strategy/identity/EntityResolutionStrategy.java"]
  envelope["strategy/identity/EnvelopeEntity.java"]
  lookup["strategy/identity/LookupEntity.java"]
  resolution["strategy/identity/EntityResolution.java"]
  target["TargetOutcome.java<br/>Original per-view result"]
  provenance["Provenance.java<br/>Original source identity"]
  migration["SchemaMigration.java<br/>Migrate schema-1 and schema-2 state"]
  store["StateStore.java<br/>Current state and installation boundary"]
  state["InMemoryState.java<br/>Memory-only installation"]
  sqlite["SqliteState.java<br/>Commit before memory installation"]
  rows["SqliteStateRows.java<br/>Schema and changed-row persistence"]
  outputProfile["OutputProfile.java<br/>Fixed view and feed identity"] -->|internal opt-in| coordinator
  sqlite -->|same transaction| output["SqliteOutput.java<br/>Append and validate retained revisions"]
  output -->|bounded public snapshot| envelopeRecord["OutputRecord.java"]
  envelopeRecord --> rowJson
  output -->|prune in the same transaction| cursor["OutputCursor.java<br/>Acknowledged offset and version"]
  output -->|validate retained suffix| historyCheck["OutputHistory.java"]
  historyCheck -->|compare recovered projection| coordinator
  postgres["PostgresState.java<br/>Internal checked transactions"]
  profile["HaStaticProfile.java<br/>Static admission and immutable binding"]
  image["PostgresImage.java<br/>Typed image and recovery checks"]
  rowJson["StateRowJson.java<br/>Shared strict storage JSON"]
  coordinator -->|internal owned transition| postgres
  postgres -->|binds configuration| profile
  postgres -->|encodes and validates state| image
  image -->|strict decoding| rowJson
  rows -->|strict decoding| rowJson
  postgres -.->|implements| store
  storedJson["StoredJson.java<br/>UTF-8 validation and wrapped JSON depth"]
  rows -->|uses row encoding limits| storedJson
  publication -->|validates identifiers and payload| storedJson
  recovery["RecoveryValidation.java<br/>Definitions, streams and validation orchestration"]
  viewRecovery["ViewRecovery.java<br/>Candidates and exposed views"]
  targetRecovery["TargetRecovery.java<br/>Retained per-target outcomes"]
  image["StateImage.java<br/>Candidates, views, identities and versions"]
  health["StorageHealth.java<br/>Service health status"]
  selection["strategy/update/FieldStrategySelection.java"]

  endpoints -->|registers at /events| ingress
  endpoints -->|reads detached snapshots| coordinator
  ingress -->|parses input| parser
  parser -.->|constructs| publication
  ingress -->|applies publication| coordinator
  ingress -.->|serialises| outcome
  coordinator -->|loads definitions and limits| config
  config -->|checks decoded definitions| configValidation
  coordinator -->|compares retained content| parser
  transitions["ViewTransitions.java<br/>Stage values and status across views"]
  status["ViewStatus.java<br/>Project public metadata"]
  coordinator -->|stages one source transition| transitions
  transitions -->|evaluates matched fields| bound
  transitions -->|compares public status| status
  coordinator -->|selects storage at startup| store
  state -.->|implements| store
  sqlite -.->|implements| store
  store -.->|owns installed image| image
  sqlite -->|loads and saves rows in a transaction| rows
  rows -->|checks restored state and configuration| recovery
  recovery -->|validates selected values and provenance| viewRecovery
  recovery -->|validates receipt outcomes| targetRecovery
  health -->|checks storage availability| coordinator
  coordinator -.->|returns| outcome
  contributionSelection["strategy/contribution/ContributionStrategySelection.java"]
  contributionStrategy["strategy/contribution/ContributionSelectionStrategy.java"]
  independent["strategy/contribution/IndependentFields.java"]
  priority["strategy/contribution/SourcePriority.java"]
  selected["strategy/contribution/SelectedContribution.java"]
  bound -->|binds selector per field| contributionSelection
  contributionSelection -->|constructs| independent
  contributionSelection -->|constructs| priority
  independent -.->|implements| contributionStrategy
  priority -.->|implements| contributionStrategy
  bound -->|selects from retained source candidates| contributionStrategy
  contributionStrategy -.->|returns value and provenance| selected
  image -.->|retains candidates by field and source| selected
  selected -.->|records source identity| provenance
  bound -->|binds configured update strategy| selection
  bound -->|binds resolver per source| entitySelection
  entitySelection -->|constructs| envelope
  entitySelection -->|constructs| lookup
  envelope -.->|implements| entityStrategy
  lookup -.->|implements| entityStrategy
  bound -->|resolves original source key| entityStrategy
  entityStrategy -.->|returns| resolution
  transitions -.->|stages per-field and per-view outcomes| target
  bound -.->|records selected field source| provenance
  rows -->|migrates before readiness| migration
```

`ViewCoordinator` serialises admission, staging and snapshot reads under one
monitor. `ViewTransitions` stages value and status changes across views, while
`ViewStatus` projects immutable metadata without allocating retained entities.
The coordinator prepares all view changes and retained identity records before
installing one complete `StateImage` through `StateStore`. `InMemoryState` installs
it directly. `SqliteState` commits changed stream/view rows and the version first,
then installs the prepared image. `BoundView` holds configuration and strategy
bindings, never entity state. Each update evaluates only its source-local candidate;
the selected contribution module then chooses the visible value. Hidden changes
replace stored candidates without advancing the snapshot version when exposed
status is unchanged. Progress, source observation and floor changes are visible
metadata and can advance the version without changing selected values.

In the [output profile](sqlite-storage.md#output-store),
the coordinator projects a touched entity only when its final view version
advances. `SqliteOutput` checks the encoded envelope against both budgets
before any state write. The live listener path still runs after commit.
The owner checks acknowledgement order under the same monitor. `SqliteState`
commits cursor advancement, pruning and accounting without changing the view.

`SqliteStateRows` owns the schema and JSON row format. `RecoveryValidation`
checks stored definitions and stream receipts, delegates retained target outcomes
to `TargetRecovery`, and delegates candidate provenance and selected values to
`ViewRecovery` before the service becomes ready. `ConfigurationValidation` checks
references and compatible strategies after startup definitions are decoded. `SchemaMigration` enriches schema-1/2
rows in that same transaction;
old receipts retain unknown (`null`) target outcomes. `BoundView` invokes its
source resolver only after matching the source/type. Unknown mappings produce
view-local rejections; publication identity keeps the source's original key.
`SqliteState` owns one exclusive connection and closes it on shutdown or storage
failure. Failed storage blocks reads and writes; `StorageHealth` reports DOWN.

`EventIngress` sends the outcome after leaving the coordinator's monitor. A
transport failure cannot undo applied state; a retry can recover the retained
result. There are no live-subscription writers in this increment.

## Track source progress and apply late policy

The progress strategy binds per source; state remains per original stream key.
Late policy binds per field and uses the watermark from before this publication.
A source promise violation is recorded even if every target rejects its values.

```mermaid
flowchart TB
  endpoints["runtime/RuntimeEndpoints.java"]
  ingress["runtime/ProgressIngress.java"]
  control["runtime/ProgressControl.java<br/>Strict watermark parser"]
  outcome["runtime/ProgressOutcome.java"]
  coordinator["runtime/ViewCoordinator.java"]
  selection["strategy/progress/ProgressStrategySelection.java"]
  strategy["strategy/progress/ProgressStrategy.java"]
  untracked["strategy/progress/UntrackedProgress.java"]
  contiguous["strategy/progress/ContiguousSequenceProgress.java"]
  state["strategy/progress/ProgressState.java<br/>Prefix, intervals and watermark receipt"]
  rejected["strategy/progress/ProgressRejected.java"]
  bound["runtime/BoundView.java"]
  lateSelection["strategy/late/LateStrategySelection.java"]
  late["strategy/late/LateDeliveryStrategy.java"]
  accept["strategy/late/AcceptLate.java"]
  reject["strategy/late/RejectBehindWatermark.java"]
  endpoints -->|registers /progress| ingress
  ingress -->|parses control| control
  ingress -->|advances scoped watermark| coordinator
  ingress -.->|serialises| outcome
  coordinator -->|binds source policy| selection
  selection -->|constructs| untracked
  selection -->|constructs| contiguous
  untracked -.->|implements| strategy
  contiguous -.->|implements| strategy
  coordinator -->|evaluates admitted data and controls| strategy
  strategy -.->|returns next immutable state| state
  contiguous -.->|reports expected capacity or contract rejection| rejected
  bound -->|binds per-field policy| lateSelection
  lateSelection -->|constructs| accept
  lateSelection -->|constructs| reject
  accept -.->|implements| late
  reject -.->|implements| late
  bound -->|checks before updating a candidate| late
```

`ViewStatus` derives bounded missing ranges through the selected progress module;
received ranges and violation flags are persisted in `StateImage.StreamState`.
`RecoveryValidation` validates progress and retained field outcomes before readiness.
Schema 4 accepts control-only streams and migrates old rows with unknown field-level
outcomes rather than invented processing history. Both ingress handlers write socket
responses after the coordinator releases its lock.

## Suggested reading paths

For publication admission, start with `runtime/EventIngress.java`, then
`PublicationJson.java` and `ViewCoordinator.java`. Follow `ViewTransitions.java`
to the selected strategy modules. For persistence, read `StateStore.java`,
`SqliteState.java`, `SqliteStateRows.java` and the recovery validators.

For delivery, follow `delivery/SnapshotSubscriptions.java`,
`SnapshotBroadcaster.java` and `OutboundWriter.java`. `OutboundQueue.java`
applies the selected slow-client strategy and accounts for waiting bytes. For configuration and runtime
registration, read `RuntimeConfiguration.java`, `ConfigurationValidation.java`
and `ViewCoordinator.define`.

Replay and authorisation remain outside the implemented contracts.

## Controlled timeline proof host

The host-side files below live under
`simulation-host/src/main/java/io/zooglass/`; production files remain under
`src/main/java/io/zooglass/`. The projects share Java packages and one application
classloader, while the production artifacts exclude every simulation adapter.

```mermaid
flowchart TB
  protocol["simulation/HostProtocol.java"] -->|framing and validated commands| host["simulation/TimelineHost.java"]
  host -->|runtime composition| runtime["runtime/TimelineRuntime.java"]
  host -->|receipt-age or explicit sequence qualification| profile["runtime/TimelineProfile.java"]
  host -->|requested-family inspection and comparison| requested["simulation/RequestedProfileAdmission.java"]
  requested -->|bounded static-memory predicate| static["runtime/StaticViewsTimelineProfile.java"]
  requested -->|explicit memory or SQLite recovery family| recovery["runtime/StaticRecoveryTimelineProfile.java"]
  recovery -->|shared field and resource rules| static
  host -->|recheck recovery startup bytes and storage| recovery
  host -->|recheck actual startup configuration| static
  requested -->|production normalization and comparison| configuration
  host -->|modelled connections| session["simulation/TimelineSession.java"]
  host -->|controlled delivery driver| driver["delivery/TimelineDelivery.java"]
  host -->|real source handler| ingress["core: runtime/EventIngress.java"]
  host -->|real subscription handler| subscriptions["core: delivery/SnapshotSubscriptions.java"]
  runtime -->|shared decoder and validation| configuration["core: runtime/RuntimeConfiguration.java"]
  runtime -->|clock and alarm injection| coordinator["core: runtime/ViewCoordinator.java"]
  driver -->|same writer and queue| broadcaster["core: delivery/SnapshotBroadcaster.java"]
```

Boxes prefixed `core:` belong to the production runtime dependency; the others
belong to the host project. Controlled timing and delivery share one turn owner:

```mermaid
flowchart LR
  runtime["runtime/TimelineRuntime.java"] -->|wall and elapsed time| clock["runtime/ControlledReceiptClock.java"]
  runtime -->|deferred wakeups| alarm["runtime/ControlledAlarmScheduler.java"]
  clock -->|global turn coordinate| turn["simulation/TurnContext.java"]
  clock -->|generation-local monotonic and continuous wall time| generation["simulation/RuntimeGeneration.java"]
  host -->|admits consecutive turn identities| admission["simulation/HostTurns.java"]
  admission -->|owns immutable clock origin| generation
  alarm -->|schedules owned alarm tasks| turn
  driver["delivery/TimelineDelivery.java"] -->|callbacks and writer handoff probe| turn
  host["simulation/TimelineHost.java"] -->|opens and closes command turn| turn
  turn -->|host-only pause diagnostics| probe["simulation/HostTimingProbe.java"]
```

The prepared `simulation-host/target/zooglass-simulation.jar` uses framed
stdin/stdout. It does not start Spring, bind a network listener or expose controls
through normal endpoints. Production `target/zooglass.jar` and the ordinary
`target/zooglass-runtime.jar` contain no host, pause probe or simulation adapters.
The [host guide](../simulation-host/README.md) explains explicit preparation and
artifact checks.

The fixed memory/unprotected proofs and the explicitly qualified `memory-arrival-v1`
document profile are supported. Initial clocks are installed before runtime
construction; effects and callbacks require the owning thread's active turn.
Arbitrary configuration, restart and protected access remain outside this POC
capability boundary; unsupported command fields fail explicitly. The handshake
identifies the actual JVM environment for bounded replay admission.
The driver owns deferred lifecycle callbacks; each writer owns and cancels its
writer/transport callbacks, stall state and held handoff. Stopped writers leave
the registry. Deferred closure still identifies the original connection even if
a session name is later reused. Turn ownership and dispatch timing are checked
before state mutation; malformed UTF-8 is rejected before command dispatch.
Lifecycle changes run in phase 0, alarms and writer tasks in phase 1, and transport
completion in phase 2; released handoffs complete in a later causal round.

## Installed recovery observations

```mermaid
flowchart LR
  host["simulation/TimelineHost.java"] -->|validate targets before opening store| adapter["runtime/TimelineRuntime.java"]
  adapter -->|controlled clocks and private database| coordinator["runtime/ViewCoordinator.java"]
  coordinator -->|production recovery and durable receipts| sqlite["runtime/SqliteState.java"]
  adapter -->|read-only installedSnapshot projection| coordinator
```

The package-private installed snapshot seam reads state without expiry, clock
samples or storage writes. Initialization reports it separately from ordinary
state-change callbacks, so observation cannot repair missing recovery.

## Controlled wall-clock updates

```mermaid
flowchart LR
  turns["simulation/HostTurns.java"] -->|validate then change wall offset| generation["simulation/RuntimeGeneration.java"]
  clock["runtime/ControlledReceiptClock.java"] -->|sample shared admitted offset| generation
  runtime["runtime/TimelineRuntime.java"] -->|inject into real runtime| clock
```

Only protocol-2 initialization and explicit wall-clock-set may install an offset.
Normal turn metadata must match it; the clock-only command does no reconciliation.

## Order host and progress boundary

```mermaid
flowchart TB
  host["simulation/TimelineHost.java"] -->|bounded configuration admission| profile["runtime/TimelineProfile.java"]
  profile -->|SQLite Order combinations| order["runtime/OrderTimelineProfile.java"]
  host -->|progress wire on typed session| progress["runtime/ProgressIngress.java (production)"]
  progress -->|advance watermark and commit| runtime["runtime/ViewCoordinator.java (production)"]
  host -->|check storage health after control| runtime
  progress -->|complete acknowledgement| session["simulation/TimelineSession.java"]
```

Simulation paths belong to `simulation-host/src/main/java/io/zooglass/`; production
paths belong to `src/main/java/io/zooglass/`. The session records a distinct
control-receipt effect. This is a private host capability, not Workbench document
progress/replay support. See [scope and gates](../../workbench/docs/timeline-order-host.md).

### Order lifecycle admission

```mermaid
flowchart LR
  protocol["simulation/HostProtocol.java"] -->|advertise SQLite Order lifecycle capability| host["simulation/TimelineHost.java"]
  host -->|inspect configuration separately from requested execution profile| profile["runtime/TimelineProfile.java"]
  host -->|validate generation and database boundary| generation["simulation/RuntimeGeneration.java"]
  host -->|recover retained production state| runtime["runtime/TimelineRuntime.java"]
```

These files belong to the separate simulation-host module. The explicit
`sqlite-order-restart-v1` execution profile reuses the bounded `sqlite-order-v1`
configuration and production SQLite recovery. Ordinary Order remains restricted
to a new database in generation 1. Both reject wall-clock adjustment.

### Sports fact and retirement admission

```mermaid
flowchart LR
  host["simulation/TimelineHost.java"] -->|require explicit profile agreement| profiles["runtime/TimelineProfile.java"]
  profiles -->|classify bounded Sports configuration| profile["runtime/SportsTimelineProfile.java"]
  host -->|dispatch control under virtual turn| retirement["runtime/FactRetirementIngress.java (production)"]
  host -->|verify storage health after dispatch| runtime["runtime/TimelineRuntime.java"]
  retirement -->|complete normalized acknowledgement| session["simulation/TimelineSession.java"]
```

The simulation-host module owns admission and controlled dispatch; the production
retirement handler owns parsing and per-view atomicity. Sports admits a new SQLite
database in generation 1, with no restart or wall-clock adjustment. See the
[Sports execution boundary](../../workbench/docs/timeline-sports-host.md).

### V3 public data projection

```mermaid
flowchart LR
  host["simulation/TimelineHost.java"] -->|one side-effect-free installed read| runtime["core: runtime/ViewCoordinator.java"]
  host -->|project that same snapshot| public["core: api/ViewSnapshot.java"]
```

The static profile returns both internal and production public snapshots. The
separate `publicSnapshots:1` capability prevents an admission-only host from being
mistaken for a V3 execution host. Existing profiles retain their raw response shape.

## Optional publication decision results

`applyExplained` shares ordinary publication processing and checks production
semantic coverage before mutation. The collector is attempt-local; it freezes the
result before installation and returns it only after success. The ordinary receipt
and storage records remain unchanged. Explained ingress shares ordinary parsing,
processing failures and receipt delivery; the controlled host records a separate
effect only when decision collection is explicitly enabled.

```mermaid
flowchart TB
  host["simulation/TimelineHost.java"] -->|opt-in explained ingress| ingress["runtime/EventIngress.java"]
  ingress -->|shared processing with optional result| coordinator["runtime/ViewCoordinator.java"]
  ingress -->|unchanged receipt bytes| session["simulation/TimelineSession.java"]
  coordinator["runtime/ViewCoordinator.java"] -->|checks coverage before processing| support["runtime/PublicationExplanationSupport.java"]
  coordinator -->|same staging path| transitions["runtime/ViewTransitions.java"]
  transitions -->|evaluates matched fields| bound["runtime/BoundView.java"]
  bound -->|actual strategy result| update["strategy/update/FieldUpdate.java"]
  bound -->|collects optional update reasons| collector["runtime/PublicationExplanation.java"]
  transitions -->|finishes matched targets| collector
  collector -->|compares existing public projection| projection["api/ViewSnapshot.java"]
  coordinator -->|freezes before install| collector
  collector -->|immutable current attempt| decision["runtime/PublicationDecision.java"]
  collector -->|pairs with ordinary outcome| result["runtime/ExplainedPublication.java"]
```

## Internal PostgreSQL ownership

These files live in `runtime/`. `OwnedRuntime` is constructed through the private
coordinator factory; it exposes captures and checked handoff, never a raw
coordinator. The explicit HA service profile below owns this path; standalone
service configuration cannot enable PostgreSQL.

```mermaid
flowchart LR
  owner["OwnedRuntime.java<br/>Acquire, recover, activate and hand off"]
  runtime["ViewCoordinator.java<br/>Real reconciliation, privately owned"]
  state["PostgresState.java<br/>Transactions and cache invalidation"]
  authority["PostgresAuthority.java<br/>Locked generation, lease and revision checks"]
  schema["PostgresSchema.java<br/>Pinned schema and bootstrap"]
  image["PostgresImage.java<br/>Complete state validation"]
  owner -->|construct and apply| runtime
  owner -->|checked capture and output permit| state
  runtime -->|install detached transition| state
  state -->|lock and check shared authority row| authority
  state -->|initialise namespace| schema
  state -->|restore validated cache| image
```

Handoff callbacks run after runtime and database locks are released. Immutable
content stays opaque until its single-use authority check succeeds. See the
[storage and ownership guide](postgresql-storage.md) for boundaries and tests.

## HA service transport

The conditional HA components replace the standalone coordinator and routes.
Policy I/O stays outside the owner gate; recipient captures and final native
authorisation remain separate checks. Readiness owns only its reserved operation.

```mermaid
flowchart TB
  settings["runtime/HaSettings.java"] -->|validate immutable profile and connection settings| owner["runtime/HaOwner.java"]
  endpoints["runtime/HaEndpoints.java"] -->|checked snapshot and bounded readiness| owner
  sockets["runtime/HaSockets.java"] -->|route publication and subscription commands| peer["runtime/HaPeer.java"]
  handshake["runtime/HaHandshake.java"] -->|negotiate and authenticate| sockets
  peer -->|serialise captures and membership changes| owner
  owner -->|acquire, recover, renew and retire| runtime["runtime/OwnedRuntime.java"]
  peer -->|retain bounded recipient captures| delivery["delivery/HaDelivery.java"]
  delivery -->|consume checked authority before release| owner
  delivery -->|recheck native identity, grant and membership| native["delivery/AuthorisedSocketTransport.java"]
  endpoints -->|recheck each HTTP chunk| http["delivery/HttpSnapshotDelivery.java"]
  commands["runtime/HaCommand.java"] -->|validate exact command shape| peer
```

## HA test tooling

These files are test-only inputs for the Workbench
[real-process fault harness](../../workbench/docs/ha-fault-harness.md). The agent
pauses actual service methods at finite barriers; it does not remove checks.
The two capture controls instead change one read fence each in isolated,
non-serving test classes. Explicit preparation precedes execution in both paths.

Paths below are relative to `zooglass/`. Dashed arrows identify instrumentation
or prepared class substitution, not production imports.

```mermaid
flowchart TB
  prepare["scripts/prepare-ha-fault-agent.py"] -->|compile and hash test agent| agent["test-support/ha-fault-agent/WriterAgent.java"]
  prepare -->|generate output permit hooks| writer["test-support/ha-fault-agent/InstrumentWriter.java"]
  prepare -->|generate write check and row-lock hooks| authority["test-support/ha-fault-agent/InstrumentAuthority.java"]
  agent -->|file barrier protocol| barrier["test-support/ha-fault-agent/WriterBarrier.java"]
  writer -.->|instrument prepared service class| output["src/main/java/io/zooglass/delivery/HaDelivery.java"]
  authority -.->|instrument prepared service class| checks["src/main/java/io/zooglass/runtime/PostgresAuthority.java"]
  controls["scripts/prepare-ha-controls.py"] -.->|isolated capture-only substitutions| checks
  test["src/test/java/io/zooglass/runtime/PostgresFenceControlsIT.java"] -->|run reference and both prepared overrides| scenario["src/test/java/io/zooglass/runtime/PostgresFenceScenario.java"]
  scenario -->|independent real-database capture assertions| checks
```

## Projection comparison tooling

The separate [projection harness](../projection-proof/README.md) compares two
prepared runtime classifiers through their common inline APIs. Its source map
shows the fixture oracle, controlled writer and timing boundaries. It is a thin
external JAR: none of these classes ships in the service, and no production
measurement hooks are added. The [Workbench runner](../../workbench/docs/source-map.md#matched-projection-cost-comparison)
owns artifact verification, process limits and the paired assessment.

## Embedded fact recovery qualification

These files live under `src/test/java/io/zooglass/` and do not enter the service or
embedded artifact. The child calls the public facade; the JDBC wrapper pauses real
commits without implementing a replacement store. The parent inspects recovered
state before retrying through the same public API.

```mermaid
flowchart LR
  test["runtime/EmbeddedFactCrashTest.java"] -->|launch / await boundary / force-kill / join| child["runtime/EmbeddedFactCrashChild.java"]
  child -->|public publish / retireFacts| api["embedded/EmbeddedRuntime.java (production)"]
  child -->|register test-only JDBC wrapper| driver["runtime/CrashBoundaryDriver.java"]
  driver -->|pause before or after real commit| sqlite["SQLite JDBC"]
  test -->|reopen / inspect / retry after death| api
```

## Browser registry adapter

The npm steps share the promotion lock. Browser publication binds the approved
plan to Central verification and the GitHub release ID.

```mermaid
flowchart LR
  command["coordinated_publication.py"] --> publish["browser_publication.py"]
  publish --> step
  docs["documentation_closeout.py"] --> latest["browser_closeout.py"]
  latest --> publish
  latest --> step
  step["releases/npm_publication.py"] -->|verify signed transfer| candidate["browser_candidate.py"]
  step -->|serialise writers| lock["github_publication.promotion_lock"]
  step -->|persist intent and result| journal["github_publication.write_new"]
  step -->|check account and role| owner["npm_owner.py"]
  step -->|reviewed authentication recovery| recovery["npm_recovery.py"]
  recovery -->|owner inventory| owner
  recovery -->|reserve one attempt| journal
  step -->|bounded public checks| registry["npm_registry.py"]
  registry -->|publish or tag| cli["npm CLI"]
  registry -->|anonymous readback| npm["registry.npmjs.org"]
```

## Embedded publication procedure

These Python tools are maintainer commands, not production runtime modules. Paths
are relative to `zooglass/embedded/`. Verification consumes explicit preparation;
no build, upload or promotion runs implicitly.

```mermaid
flowchart TB
  publish["publish.py"] -->|verify signed bundle| bundle["release_bundle.py"]
  bundle -->|qualify unsigned bytes| release["release.py / compatibility.py"]
  release -->|stage current version and verify rendered coordinates| javadoc["release_javadoc.py"]
  javadoc -->|two explicit release slots; historical versions unchanged| package["../src/main/java/io/zooglass/embedded/package-info.java"]
  publish -->|explicit manual mutations| central["central.py"]
  publish -->|require pinned staged report| verify["remote_consumer.py"]
  verify -->|run retained consumers offline| consumers["verify.py"]
```

```mermaid
flowchart TB
  rehearsal["prepare_publication_rehearsal.py"] -->|temporary test-key signing| bundle["release_bundle.py"]
  rehearsal -->|local HTTP preparation| fixture["prepare_remote_fixture.py"]
  fixture -->|mark fixture-only provenance| prepare["prepare_remote_consumer.py"]
  prepare -->|fresh Maven resolution| gateway["remote_repository.py"]
  gateway -->|fixed-host authenticated fetch| central["central.py"]
```

## Coordinated admission and publication

The admission layer verifies actual retained evidence before the concrete publication
adapters run. Asset preparation preserves the signed package and documentation ZIP;
the immutable index joins those bytes without future deployment state. GitHub draft
verification gates Central promotion, and actual public Central evidence gates GitHub
publication. Both GitHub mutations keep latest unchanged. Paths are relative to
`zooglass/`; the website module lives in its separate repository.

```mermaid
flowchart TD
  staging["releases/central_publication.py"] -->|revalidate pinned request| admission["releases/admission.py"]
  admission -->|verify signed combined bytes and local qualification| package["releases/signed_package.py"]
  admission -->|verify complete candidate reports| reports["releases/operational.py + example_qualification.py + ha_qualification.py"]
  admission -->|verify pinned documentation and receipt| website["website documentation/import_handoff.py"]
  admission -->|bind notes and reader review to this edition| review["pinned qualification record"]
  staging -->|private staging and ambiguous-upload recovery| publication["embedded/publish.py"]
  cli["releases/coordinated_publication.py"] -->|reuse admission and journal| staging
  cli -->|freeze or reverify exact asset index| assets["releases/release_assets.py"]
  assets -->|recheck original signed bytes| package
  admission -->|signed inputs and qualification| browserGate["releases/browser_admission.py"]
  assets -->|offline format 2| browserAssets["releases/browser_assets.py"]
  browserAssets -->|same signed transfer and downloads| browserCandidate["releases/browser_candidate.py"]
  browserGate --> browserCandidate
  cli -->|draft assets and publication without latest| github["releases/github_publication.py"]
  editorial["releases/edit_release_page.py"] -->|locked original asset checks before and after body edit| github
  editorial -->|explicit pinned old/new bodies and release identity| body["releases/release_page.py"]
  github -->|original notes by default; explicit revision for published checks| body
  public -->|same explicit body expectation on both observations| body
  editorial -->|edit body, preserve tag; never retry mutation| api
  github -->|durable intents and fresh remote byte checks| api["releases/github_client.py"]
  cli -->|fresh draft plus staged consumer gate| publication
  publication -->|existing bounded API transport| central["embedded/central.py"]
  cli -->|require actual public Central report| consumer["embedded/remote_consumer.py"]
  consumer -->|isolate verifier subprocess credentials| environment["embedded/publisher_environment.py"]
  package -->|isolate GPG and source-identity checks| environment
  cli -->|verify unauthenticated published service| public["releases/public_service.py"]
  public -->|download versioned assets and inspect public tag| api
  public -->|verify downloaded signatures before and after execution| package
  public -->|six extracted service checks without builds| checks["releases/service_checks.py"]
```

`github_client.py` also owns bounded read-after-write observation, shared by draft
creation and documentation Latest promotion. It observes only known stale states
and never retries mutations. `public_service.py` gives its standalone check child
a copied environment without publisher credentials or the HA-only fault-agent
selector; the parent admission environment and release-JAR pins remain intact.

The public browser check reuses the downloaded release and the three-engine
test harness. Its report gates documentation activation and latest promotion.

```mermaid
flowchart LR
  cli["coordinated_publication.py"] --> browser
  close["browser_closeout.py"] --> browser
  browser["releases/public_browser.py"] -->|pinned downloads| service["public_service_evidence.py"]
  browser -->|fresh npm install and file comparison| exports["clients/browser/release/consumer.py"]
  browser -->|downloaded ZIP and JAR| engines["browser_qualification.check_static"]
  fixture["test_browser_install.py"] -->|loopback registry| browser
```

Public service evidence keeps `releaseReady: false`. Numbered documentation
activation/public verification, website, GitHub and browser npm latest promotion and
closeout remain separate gates. The documentation ZIP's original candidate/preview
metadata stays unchanged; a verified activation overlay supplies publication state
without replacing the content asset. All retained combined editions keep their
original publication authority and exact bundle entries.

```mermaid
flowchart TD
  cli["releases/documentation_publication.py"] --> activation["releases/activation.py"]
  activation --> retained["releases/public_service_evidence.py"]
  activation --> admission["releases/coordinated_publication.py"]
  activation --> handoff["original full handoff + pinned reader review"]
  cli --> site["releases/site_evidence.py"]
  site --> website["website rendered inventory + public bytes"]
  cli --> hosting["releases/hosting_qualification.py"]
  hosting --> isolated["isolated actual Pages activation and rollback evidence"]
  cli --> closeout["releases/documentation_closeout.py"]
  closeout --> site
  closeout --> pages["releases/pages_evidence.py"]
  closeout --> hosting
  pages --> runs["actual Pages workflow and deployment IDs"]
  pages -->|verify uploaded site bytes| recovery["releases/actions_recovery.py"]
  hosting -->|verify qualification artifacts| recovery
  recovery -->|bounded authenticated download| github
  closeout --> github["releases/github_client.py"]
```

Pages deployment is a separate website workflow. The CLI verifies numbered public
bytes before latest approval, verifies the latest deployment before GitHub latest,
and requires an explicit activation hash for that mutation. The final closeout
rechecks both pointers. Offline tests do not establish actual hosting qualification.

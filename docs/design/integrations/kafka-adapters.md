# Kafka adapters in both directions

Proposal, 1 December 2026, based on ZooGlass `c66a76b`. This plans Kafka input
and output as part of the integration programme. Neither adapter nor the durable
output facility described here exists yet. The publication client and durable
application-outbox example are delivered in PRs #240 and #241.

A company should be able to feed order, payment and delivery records from Kafka
into ZooGlass, then publish the resulting order views to Kafka for other systems
to consume. ZooGlass owns reconciliation. The adapters own Kafka transport,
translation and delivery coordination. A resulting view is information, not an
instruction to charge a card or dispatch an order.

## Delivery choice

Build Kafka input first, then a durable runtime output facility and Kafka output.
Keep both directions in one programme, with separately useful delivery gates.
Do not call a WebSocket forwarding example the downstream adapter: a disconnected
subscriber cannot recover intermediate changes. A latest-state mirror remains a
possible separate product, but is not the proposed downstream guarantee.

| Direction        | Proposed first guarantee                                                                                                                       | Existing foundation                                                 | Work required                                                                         |
| ---------------- | ---------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------- | ------------------------------------------------------------------------------------- |
| Kafka → ZooGlass | At-least-once delivery of admitted records, with stable publication identity and durable required-target confirmation before advancing offsets | Publication client, SQLite receipts and application journal pattern | Kafka consumer, durable assignment/resolution journal, mapping and recovery controls  |
| ZooGlass → Kafka | At-least-once delivery of each committed selected view revision after an explicit activation boundary, with stable output identity             | Runtime storage transactions and view-change calculation            | Atomic output journal, retained cursor protocol, Kafka producer and recovery controls |

Neither direction promises an atomic transaction spanning Kafka and ZooGlass.
Kafka transactions do not include ZooGlass storage. Duplicate delivery is explicit;
applications acting on output need durable deduplication and their own side-effect
contract. See [Kafka's delivery semantics](https://kafka.apache.org/42/design/design/).

## Packaging and first supported profile

Supply runnable adapters, configuration validation, health/status commands,
recovery instructions and a combined example. Keep Kafka dependencies outside the
ZooGlass runtime. Proposed layout is `adapters/kafka/`, with separate input and
output entry points and cohesive mapping, journal and transport modules. Shared
code should cover actual common responsibilities, not a generic connector framework.

Start with one adapter process per direction on the ZooGlass operator host, one
standalone SQLite runtime, fixed configured views and bounded source/entity counts.
Use the existing protected loopback operator boundary, not an exposed proxy for
`/events`. Kafka itself can be remote, with TLS, hostname verification and explicitly
configured SASL/ACL credentials. Secrets are supplied separately from configuration
and never stored in evidence or payload logs. Memory and HA runtime profiles are
excluded from the initial durability guarantee.

**Packaging gate before implementation:** compare a standalone Node adapter using
the existing publication client, a standalone Java adapter using Apache's client,
and Kafka Connect plugins. Prefer Node if a maintained client exposes the required
position metadata, integer precision, bounded buffering and producer recovery
behaviour. Otherwise propose Java with a small reviewed wire-client boundary;
do not duplicate reconciliation or hide a Java bridge inside the Node package.
Pin client, broker and runtime versions only after this compatibility exercise.

Kafka Connect is attractive for companies already operating it. From Connect's
perspective, input to ZooGlass would be a _sink connector_, and output from ZooGlass
a _source connector_. Distributed task movement cannot inherit the sole-owner
assumption below. Connect packaging therefore needs its own ownership/offset proof;
it is not included simply by wrapping the first adapter. The packaging decision
must record that trade-off against deployment needs before code starts.

```mermaid
flowchart LR
    K[Kafka input topics] -->|Records and positions| I[Kafka input adapter]
    I -->|Immutable mapping and resolution| J[Input journal]
    I -->|Publications| Z[ZooGlass runtime]
    Z -->|Durable required-target receipts| I
    I -->|Resolved next positions| K
    Z -->|One storage transaction| S[View state and output journal]
    S -->|Protected retained output API| O[Kafka output adapter]
    O -->|Keyed view revision envelopes| T[Kafka output topic]
    T -->|Confirmed transaction commit| O
    O -->|Acknowledge resolved prefix| S
```

## Input: identity, order and checkpoint ownership

The first example consumes three fixed topics, mapped to distinct configured
sources for orders, payments and deliveries. JSON keys identify an order. One
order stays in one partition within each source topic. The topics are independent;
there is no order or atomic transaction across them. The view reports incomplete
contributions until its configured requirements are met.

Use one of two explicitly separate mapping contracts. The first delivery qualifies
only **log-position order**, following the accepted [broker design](brokers-and-logs.md).
A later producer-revision profile can preserve business revisions when required.

For log-position order, bind the source epoch to cluster identity, topic identity,
partition topology and mapping version. Map offset plus one to the publication
sequence, checked as an exact integer within ZooGlass's supported range. Persist
source/entity-to-partition binding. Topic recreation, topology changes, cross-partition
movement and mapping changes stop the adapter for migration. Offsets interleave
entities and may have gaps; they are neither per-entity progress nor watermarks.

Replaying one Kafka record retains its identity. Appending the same business event
at a different offset creates a different record and may replace newer business
state. This profile requires append order to be the intended application order;
it is unsuitable where business revisions must override arrival order. The guide
must make this choice visible rather than advertise universal event deduplication.

### Initialisation and normal operation

1. Require explicit topic/partition inventory, source mappings, required-target
   policy, journal limits and start positions. Disable auto-commit and automatic
   offset reset. Use `read_committed` for transactional input. Require delete-only
   input retention for this initial history-consumption recipe; compacted bootstrap
   and Kafka null-value tombstones need separate mapping and are rejected here.
2. At initialisation, save the broker/topic identities, starting next positions,
   mapping digest and continuity declaration. Starting at an operator-selected
   position explicitly omits earlier history; it does not prove a complete initial
   view. Verify retained starting positions before consumption.
3. Use explicit partition assignment and one global in-flight publication. There
   is no automatic group rebalance or replacement. An exclusively owned local
   journal prevents a second local worker; deployments must prevent a second host
   using the same source/group identity and reserve each ZooGlass source/epoch for
   this adapter. A Kafka group ID alone is not fencing.
4. Save the record identity, a digest of the original key, value and mapping-relevant
   headers, exact translated bytes, target policy and pending
   outcome before sending. Reuse journalled bytes across retry and software changes.
   On restart resolve pending work before admitting later records. A conflict in
   content or configuration stops delivery and preserves evidence.
5. Require a correlated `committed/sqlite` or `duplicate/alreadyCommitted` receipt
   with accepted evidence for every required target and field.
   Save that resolution before committing Kafka's next position. Commit only the
   resolved prefix of each partition, never the whole fetched batch accidentally.
   Use the selected client's next-position/leader-epoch metadata where available;
   do not assume contiguous offsets. The Java reference specifies this in the
   [consumer contract](https://kafka.apache.org/42/javadoc/org/apache/kafka/clients/consumer/KafkaConsumer.html).
6. Reconcile the broker checkpoint with the durable local prefix after restart.
   Behind can replay retained resolved records; ahead of proven effects, missing
   journal, reset group or truncated input requires reconciliation. An initialised
   adapter never treats an absent checkpoint as permission to choose a new start.
   The operator must also establish continuity of the target SQLite store.
   Restoring an older store can erase admitted effects even if Kafka and the input
   journal still agree. A matching endpoint, tenant or configuration cannot prove
   continuity. Stop for coordinated recovery when it is uncertain.

A lost receipt can cause another publication attempt under the original identity.
A lost Kafka commit response can cause replay of already resolved work. Neither
allocates a fresh identity. A permanent rejection, unknown outcome after finite
retry, unsupported record or full journal pauses intake and dispatch; no automatic
skip, dead-letter acknowledgement or fresh sequence repairs it.

The first journal retains finite evidence without automatic pruning. Its capacity
is an explicit stop condition, not an indefinitely running production promise.
A practical unattended profile needs a separately verified checkpoint/retention
compaction rule. Kafka retention, local replay evidence and ZooGlass's numerical
identity window are distinct bounds. Stop on an expired input boundary; do not
silently skip missing records. Lifetime ZooGlass stream capacity also remains finite.

The poll owner must bound both records returned to the application and internal
client fetch buffers. Configure maximum record/batch sizes and broker-compatible
fetch limits, including any client behaviour that admits an oversized first batch.
A packaging spike must demonstrate bounded memory and shutdown while ZooGlass is
blocked. Input waiting time, broker lag and ZooGlass receipt age are separate metrics.

## Output: a runtime capability, then an adapter

The first output is a retained stream of full selected view/entity revisions.
It includes changed data, provenance, readiness and freshness status whenever a
new visible revision is committed. No-change publications and duplicate admission
do not invent output revisions. Rejections and decision explanations remain separate
from the view stream. This is every committed selected revision, not every input,
every physical deadline or a business audit log.

### Atomic durable intent

Add an opt-in storage transaction that commits view changes and immutable output
records together. The existing `ViewCoordinator` installs state before notifying
live consumers; attaching an output write to that notification leaves a crash gap.
Refactor the storage boundary, not just `publishChanges`.

The storage design must cover publication changes, timer-driven freshness changes
and recovery-time reconciliation. Include a mutation-path inventory and demonstrate
that no admitted path can commit a selected visible revision without its output.
The initial output profile may exclude facts, progress, retirement and dynamic view
creation, but must reject those combinations explicitly and retain ordinary and
freshness-driven changes. Deterministic tests should exercise this real production
commit path. They cannot substitute for real Kafka/process failure tests.

Use a persistent output-history identity, a monotonically allocated journal cursor
and a per-transaction ordinal. Allocate them in the same commit as state and bytes.
An output envelope includes schema version, output ID, view/entity identity, view
version, configuration identity, change kind and the exact full snapshot. Use an
unambiguous encoded composite key for deployment history/view/entity. A view version
alone is not globally unique or safe across rebuilds. Bind each output ID to one
immutable byte sequence. Replay uses that sequence even if configuration or
wall time has changed.

Fresh installations begin capture before inputs are admitted. Enabling capture on
an existing store requires a bounded, atomic baseline-and-cursor cut with input and
timer mutations coordinated. If that cannot fit the supported bounds, refuse
activation and require a separately planned rebuild. Historical revisions before
activation are not reconstructed. Persist activation state so restart cannot repeat
it as a new history. Empty data is an explicit snapshot value, never an inferred
Kafka tombstone or access-refusal deletion.

### Retention, capacity and access

Expose a protected loopback output read/ack interface for one configured destination,
with bounded pages and an explicit oldest/newest cursor. Acknowledgement covers only
records whose Kafka transaction has committed, and advances only a contiguous
prefix. After a lost acknowledgement response, read the durable acknowledged
position for the same history and destination before retrying. Reject wrong
generations and unknown or out-of-range positions. No runtime file access by the
adapter. Proposed endpoints and wire/schema details belong to the output contract
slice before implementation; this document does not reserve API paths.

Unacknowledged records cannot expire silently. Capacity exhaustion must prevent the
associated state transaction rather than commit state without output. Timer-driven
changes need the same rule: retain the due work, avoid a busy loop, mark the runtime
unavailable for fresh reads/receipts and resume reconciliation when capacity returns.
Do not keep claiming freshness while its required transition cannot commit. This
also applies at startup. SQLite can reconcile stale views before the runtime becomes
ready. If the journal is full, its owner must still admit protected reads and
acknowledgements of already committed outputs while normal service stays unavailable.
Draining those rows must allow the blocked recovery transaction to finish.
Prove that each admitted atomic batch fits an empty journal, including batches
that change several entities at once. A batch that exceeds this bound needs an
explicit stop and recovery policy. The storage contract must settle these cases
before output implementation.

Bound journal bytes/rows, record size, unacknowledged age, read batches and producer
buffers. Match the largest encoded output record to the producer and topic size
limits before admission. Reclaim acknowledged rows through a crash-safe retention
transaction, keeping a durable floor that rejects stale acknowledgements/replays. Acknowledged
output is not an indefinite replay archive; Kafka retention and consumer lag decide
how long downstream consumers can recover. An optional compacted latest-state topic
would have different history semantics and is outside the first output profile.

This export is an operator-authorised data release to a configured Kafka destination,
not a viewer subscription whose grants follow each reader. Use an explicit view
allowlist, Kafka producer ACLs and documented destination retention. Revoking export
credentials stops new attempts but cannot retract records already in Kafka. A required
purge needs a separate downstream data-governance contract. Never log full snapshots,
Kafka secrets or bearer credentials.

### Kafka append and recovery

Use a keyed, delete-only output topic with fixed partition count, broker/topic
identity checks, `acks=all`, compatible durability policy and idempotence enabled.
Freeze the key encoding and partitioner so each resource keeps its partition. Pin and verify
broker replication/minimum-ISR settings for the qualified profile; a single-broker
local fixture proves process logic, not broker-loss durability. Require consumers
to process stable output IDs and preserve per-key order; there is no cross-key Kafka
ordering promise or atomic multi-view visibility.

One output is outstanding globally in the first adapter. Save or retain its original
bytes until Kafka confirms the transaction commit, then acknowledge the runtime
cursor. A crash between transaction commit and cursor acknowledgement can append
the same output ID again after restart. Consumers must handle this explicitly.
Producer idempotence helps transport retries within its supported session; it does not make application replay after a
restart exactly once. See [producer configuration](https://kafka.apache.org/42/configuration/producer-configs/).

Before implementing output, qualify a stable `transactional.id` unique to the
logical exporter and destination. Recovery must fence the previous producer and
settle its transactions. Downstream consumers use `read_committed`. A successful individual
send callback still leaves the cursor pending. On a commit timeout, retry that
commit within the client's recovery contract or close the producer and initialise
its replacement under the same transactional ID before replaying. A replay can
duplicate a committed output ID. See the [Kafka producer transaction contract](https://kafka.apache.org/42/javadoc/org/apache/kafka/clients/producer/KafkaProducer.html).
Do not send a later output while an older request could subsequently become
visible. If the selected client cannot
prove this boundary, stop the adapter with retained work rather than progress on
a timeout. Kafka fencing does not fence a stale worker's ZooGlass acknowledgements;
the protected acknowledgement protocol also needs a persistent worker generation.

Replacement workers require exclusive local ownership; cross-host automatic
failover remains excluded even with Kafka producer fencing. Storage rollback,
cloning or restored Kafka checkpoints require an operator stop and reconciliation
of both histories. A new output-history ID alone does not repair downstream state
or rediscover output lost in a restore. Source/output topics must be disjoint and
configuration must reject direct feedback loops; cross-system loops remain an
explicit deployment responsibility.

## Delivery slices and stop conditions

These are planning ranges, not automatic implementation or merge authority. Aim for
one design PR now, then approximately 7–10 implementation/contract PRs, with each
accepted slice useful and independently verified. Re-estimate after client selection
and the output storage design; avoid starting a general streaming platform.

| Slice                             | Deliverable and completion gate                                                                                                                                        | Indicative PRs |
| --------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------- | -------------- |
| Contract and client qualification | Pin versions, language, packaging, bounds, ownership and exact input mapping; prove metadata/precision/buffering and producer ambiguity handling with a finite fixture | 1              |
| Kafka input                       | Journal, mapping, explicit offsets, pause/recovery and protected publication; real restart/checkpoint failure proof and operator guide                                 | 2–3            |
| Durable output contract           | Storage/mutation inventory, activation, schema, cursor/ack generation, quota and freshness-unavailability semantics; independent review before code                    | 1              |
| Runtime output facility           | Atomic storage and recovery, protected read/ack path, capacity behaviour and deterministic boundary tests                                                              | 1–2            |
| Kafka output                      | Producer fencing, stable envelopes, acknowledgements and crash/duplicate proof                                                                                         | 1–2            |
| Combined acceptance               | Runnable order/payment/delivery example, downstream consumer with durable deduplication, security/recovery guide and evidence map                                      | 1              |

The durable output contract also scopes the relevant part of the existing downstream
stream/output direction. It is not a separate hidden programme or an obligation to
support arbitrary destinations immediately. Input can be accepted and shipped while
output remains under design. Publish a support matrix for each delivered direction.

## Verification and useful completion

Use independently expected record identities, Kafka offsets, ZooGlass receipts and
snapshots, output IDs and downstream state. Inject failures at observed boundaries,
not sleeps chosen to make a race likely. Use prepared ZooGlass JARs; integration tests
must not build them. Pin a local Kafka fixture; no paid cloud environment is needed
for the first correctness qualification. CI selects Kafka tests only where relevant.

- Input: crash before journal commit, after ZooGlass commit before receipt save,
  after local resolution before Kafka checkpoint, and after checkpoint acknowledgement
  loss. Verify original bytes and no checkpoint ahead of required effects.
- Identity/order: interleaved entities, offset gaps, large exact offsets and overflow,
  repeated business events at new positions, wrong partition, recreated topic,
  changed mapping, retention loss and explicit starts with incomplete history.
- Ownership/security: second worker, denied Kafka ACLs, invalid TLS credentials,
  revoked ZooGlass access, stopped input with bounded fetch memory and clean shutdown.
- Output: state/output transaction rollback, crash after commit before read, Kafka
  append with lost confirmation, producer replacement/fencing, stale cursor owner,
  lost runtime acknowledgement response, duplicate output, restart and no older
  output overtaking newer output for a key. While the relay is offline, commit
  A → B → A for one key and require all three revision IDs after recovery.
- Runtime: activation racing input/timer changes, no-change/duplicate input, freshness
  changes without new input, output capacity exhaustion and resumed due work,
  full journal at startup with several overdue entities, an atomic batch that cannot
  fit, invalid cursor/floor, database restore and rejected unsupported profiles.
- End to end: combine three source topics into one order view, retain missing/stale
  contribution status, interrupt both directions and compare a downstream consumer's
  deduplicated revisions and final state with independent expected results. The
  example consumer records each output ID and its local effect in one transaction
  before advancing its Kafka position. Replay the same ID after a lost offset commit.

Complete the programme only when another developer can run both directions, reproduce
recovery and understand what duplicates, retention and outages mean. Distributed
Connect workers, automated failover, schema-registry formats, arbitrary transforms,
compacted-input bootstrap, partition expansion and end-to-end exactly-once effects
remain explicit follow-ons, not implied claims.

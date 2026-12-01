# Kafka upstream adapter

Proposal, revised 1 December 2026, based on ZooGlass `c66a76b`. This programme
covers Kafka → ZooGlass only. No Kafka adapter is implemented yet. The publication
client and durable application-outbox example are delivered in PRs #240 and #241.

A company should be able to feed order, payment and delivery records from Kafka
into ZooGlass and consume the reconciled views through its existing interfaces.
ZooGlass owns reconciliation; the adapter owns Kafka consumption, translation and
checkpoint coordination. The proposed guarantee is at-least-once delivery of
admitted records with stable publication identity and durable required-target
confirmation before offsets advance, within the stated ownership and retention bounds.

Durable downstream output remains a separate, unscheduled decision under the
[consumer design](consumers.md). Input recovery must coordinate two durable systems.
Kafka transactions do not make consumer offsets atomic with ZooGlass storage; see [Kafka's delivery semantics](https://kafka.apache.org/42/design/design/).

## Packaging and first supported profile

Supply a runnable adapter, configuration validation, health/status commands,
recovery instructions and an order example. Keep Kafka dependencies outside the
ZooGlass runtime. Proposed layout is `adapters/kafka/`, with cohesive mapping,
journal and consumer-transport modules. Do not introduce a generic connector framework.

Start with one adapter process on the ZooGlass operator host, one standalone SQLite
runtime, fixed configured views and bounded source/entity counts. Use the existing
protected loopback operator boundary, not an exposed proxy for `/events`. Kafka can
be remote, with TLS, hostname verification and explicitly configured SASL/ACL
credentials. Secrets are supplied separately and never stored in evidence or payload
logs. Memory and HA runtime profiles are excluded from this durability guarantee.

**Packaging gate before implementation:** compare a standalone Node adapter using
the existing publication client, a standalone Java adapter using Apache's client,
and a Kafka Connect sink plugin. Prefer Node if a maintained client exposes the
required next-position metadata, integer precision, bounded fetch buffering and
consumer recovery behaviour. Otherwise propose Java with a small reviewed wire-client
boundary. Do not duplicate reconciliation or hide a Java bridge inside the Node
package. Pin client, broker and runtime versions after this compatibility exercise.

Kafka Connect is attractive for existing Connect deployments. Kafka → ZooGlass is
a sink connector in Connect terminology. Distributed task movement cannot inherit
the sole-owner assumption below; it requires its own ownership and offset proof.
The packaging decision must record this trade-off before code starts. Distributed
Connect operation is not included simply by wrapping the first adapter.

```mermaid
flowchart LR
    K[Kafka input topics] -->|Records and positions| I[Kafka input adapter]
    I -->|Immutable mapping and resolution| J[Input journal]
    I -->|Publications| Z[ZooGlass runtime]
    Z -->|Durable required-target receipts| I
    I -->|Resolved next positions| K
    Z -->|Existing snapshots and live views| A[Application consumers]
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

## Delivery slices and stop conditions

Plan one design PR, then approximately 3–5 further PRs. Re-estimate after client
qualification. These are review units, not implementation or merge authorisation.

| Slice                                   | Deliverable and completion gate                                                                                                                               | Indicative PRs |
| --------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------- | -------------- |
| Client and input contract qualification | Pin versions, packaging, bounds, ownership and exact mapping; verify next-position metadata, precision, buffering and consumer recovery with a finite fixture | 1              |
| Kafka input implementation              | Durable journal, mapping, explicit offsets, pause/recovery and protected publication; real process/checkpoint failure proof                                   | 1–2            |
| Acceptance and guide                    | Runnable three-topic order example, security/restore instructions, support matrix and independent developer walkthrough                                       | 1–2            |

Stop and reassess if the selected client cannot meet the contract, the intended
source cannot supply the admitted order/identity rules, or the sole-owner finite
profile is unsuitable for the first adopter. Do not quietly add distributed
ownership or an unbounded retention abstraction to make the example fit.

## Verification and useful completion

Use independently expected Kafka record identities and offsets, ZooGlass receipts
and snapshots. Inject failures at observed boundaries. Use prepared ZooGlass JARs;
integration tests must not build them. Pin a local Kafka fixture; no paid cloud
setup is needed for the first correctness qualification. A single-broker fixture
does not qualify broker-loss durability. Select Kafka CI tests where relevant.

- Crash before journal commit, after ZooGlass commit before receipt save, after
  local resolution before Kafka checkpoint, and after a lost checkpoint response.
  Require original bytes and no checkpoint ahead of required effects.
- Exercise interleaved entities, offset gaps, exact large offsets and overflow,
  repeated business events at new positions, wrong partitions, recreated topics,
  changed mappings, retention loss and explicit starts with incomplete history.
- Verify second-worker refusal, denied Kafka ACLs, invalid TLS credentials,
  revoked ZooGlass access, bounded fetching while stopped and clean shutdown.
- Cover journal capacity, memory-only receipts, rejected/missing required targets,
  conflicting input and coordinated recovery after restoring an older target store.
- Combine three source topics into an order view, including missing/stale contribution
  status. Interrupt the adapter and service, then compare receipts and view state
  with independent expectations through ZooGlass's existing viewer interfaces.
- Have a developer outside the implementation team configure the example and recover
  it from a lost receipt using the guide; record friction and unresolved assumptions.

Completion means another developer can run Kafka input, reproduce recovery and
understand its limits. Distributed Connect workers, automated failover, schema-registry
formats, arbitrary transforms, compacted-input bootstrap, partition expansion and
unattended journal compaction remain separate follow-ons. Kafka output is outside
this programme entirely.

## Recommended alternative upstream source: RabbitMQ

Recommend a **RabbitMQ queue adapter** as the next candidate alongside Kafka, not
as a second implementation automatically added to this plan. It would exercise
acknowledged-message delivery, complementing Kafka's replayable partitioned log.
Both fit the accepted [broker and queue design](brokers-and-logs.md), while requiring
different acknowledgement and recovery code.

Bind a dedicated durable quorum queue to the relevant exchange and routing keys.
Existing application workers keep consuming from their own queue. Coverage begins
with messages routed to the adapter queue after its binding exists. A publisher
confirm alone cannot establish that a message reached this particular queue.

Use one local consumer, bounded prefetch and manual individual acknowledgements
after durable required-target resolution. The producer assigns increasing positive
revisions per entity across relevant event types. The source, epoch, entity and
revision can identify a logical publication if retries preserve its identity and
content. Delivery tags are channel-scoped,
not publication identities. Redelivery after reconnect must use its current channel
and tag. See [RabbitMQ acknowledgements](https://www.rabbitmq.com/docs/confirms) and
[quorum queues](https://www.rabbitmq.com/docs/quorum-queues).

Retain immutable publications and resolved evidence locally. The queue does not
confirm each consumer acknowledgement, so recovery cannot wait indefinitely for
proof that an acknowledgement arrived. Match redelivery to retained identity and
content; never allocate a fresh sequence to repair uncertainty. Bound evidence,
replay assumptions and lifetime streams explicitly. Producer confirms, queue
replication, delivery limits, TTL, overflow, acknowledgement timeouts and dead-letter
policies must be qualified together so a poison message or prolonged outage cannot
silently become successful delivery. This is proposed scope, not a verified recipe.

| Alternative                                        | Why it is useful                                                                      | Main trade-off                                                                          | Rough first delivery                                               |
| -------------------------------------------------- | ------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------- | ------------------------------------------------------------------ |
| RabbitMQ queue                                     | Tests a second enterprise messaging model while reusing publication/receipt contracts | Needs stable producer identity/revisions and safe acknowledgement recovery              | Medium; about 3–5 PRs including contract, implementation and guide |
| Business webhooks                                  | Adds a different integration category and public HTTP ingress                         | Requires a selected provider's signature, retry and event-order contract                | Medium–large; about 3–5 PRs                                        |
| Database CDC through an established capture engine | Connects existing stored business data                                                | Snapshot/change handover, schema evolution and source resource management broaden scope | Large; about 4–6 PRs                                               |

RabbitMQ is the preferred alternative for a team already publishing business
events to AMQP exchanges. A dedicated queue gives ZooGlass its own delivery
lifecycle and reuses the publication client and required-target policy. A named customer source would
override this recommendation: choose webhooks or CDC if that is where their data
actually lives. If the goal is to prove coverage across different categories rather
than messaging models, webhooks are the stronger alternative. Estimates assume one
bounded profile, real-interface recovery tests and a runnable guide. No RabbitMQ,
webhook or CDC implementation is selected by this recommendation.

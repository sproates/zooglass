# Kafka and RabbitMQ upstream adapters

Programme design accepted in PR #242 (`3a005b8`), 1 December 2026. This programme
covers Kafka → ZooGlass and RabbitMQ → ZooGlass. The [Kafka local recovery profile](../../../adapters/kafka/README.md)
delivered the journal and fixed-assignment consumer in PR #245. Remote TLS/SCRAM
security qualification followed in PR #246, bounded heap evidence in PR #250 and
checkpoint interruption recovery in PR #251, and coordinated cold restoration in
PR #252. Admission crash and target-refusal evidence followed in PR #253.
Identity and explicit-start continuity evidence is delivered in PR #254.
PR #255 delivered the three-source example and final bounded Kafka qualification.
RabbitMQ is not implemented. Publication clients and the durable application-outbox example
are delivered in PRs #240, #241 and #244.

A company should be able to feed order, payment and delivery records from Kafka
or RabbitMQ into ZooGlass and consume the reconciled views through its existing interfaces.
ZooGlass owns reconciliation; each adapter owns its broker consumption, translation
and acknowledgement coordination. The proposed guarantee is at-least-once delivery of
admitted records with stable publication identity and durable required-target
confirmation before Kafka offsets advance or RabbitMQ deliveries are acknowledged,
within the stated ownership and retention bounds.

Durable downstream output remains a separate, unscheduled decision under the
[consumer design](consumers.md). Input recovery must coordinate two durable systems.
Kafka transactions do not make consumer offsets atomic with ZooGlass storage; see [Kafka's delivery semantics](https://kafka.apache.org/42/design/design/).

## Packaging and first supported profiles

Supply two runnable adapters, configuration validation, health/status commands,
recovery instructions and examples. Keep broker dependencies outside ZooGlass.
Proposed layout is `adapters/kafka/` and `adapters/rabbitmq/`, each with cohesive
mapping, journal and consumer-transport modules. Reuse the publication client and
proven journal primitives where appropriate; keep offset and channel-acknowledgement
state machines separate. Do not introduce a generic connector framework.

Start with one process per adapter on the ZooGlass operator host, one standalone SQLite
runtime, fixed configured views and bounded source/entity counts. Use the existing
protected loopback operator boundary, not an exposed proxy for `/events`. Brokers can
be remote, with TLS, hostname verification and broker-specific credentials and permissions. Secrets are supplied separately and never stored in evidence or payload
logs. Memory and HA runtime profiles are excluded from this durability guarantee.

The [client qualification proposal](kafka-client-qualification.md) selects Apache
Java 4.2.2 after finite local API checks. The local journal/recovery integration and secure broker
proofs are delivered; PR #255 completed acceptance for the bounded Kafka profile. The comparison below records the original selection gate.

**Kafka packaging gate:** compare a standalone Node adapter using
the existing publication client, a standalone Java adapter using Apache's client,
and a Kafka Connect sink plugin. Prefer Node if a maintained client exposes the
required next-position metadata, integer precision, bounded fetch buffering and
consumer recovery behaviour. If no Node client qualifies, assess Java with a small
reviewed wire-client boundary.

**RabbitMQ packaging gate:** independently qualify an AMQP 0-9-1 client with
explicit channel ownership, bounded prefetch, cancellation and manual acknowledgements.
Prefer reuse of the Node publication client. Pin each client, broker and runtime
version after qualification.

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
    R[RabbitMQ dedicated queue] -->|Deliveries| Q[RabbitMQ input adapter]
    Q -->|Immutable identity and resolution| L[Separate input journal]
    Q -->|Publications| Z
    Z -->|Durable required-target receipts| Q
    Q -->|Resolved delivery acknowledgements| R
    Z -->|Existing snapshots and live views| A[Application consumers]
```

## Kafka: identity, order and checkpoint ownership

The first example consumes three fixed topics, mapped to distinct configured
sources for orders, payments and deliveries. The strict UTF-8 key identifies the order; the value is a JSON object. One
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

## RabbitMQ: identity and delivery ownership

RabbitMQ queue ingestion is selected alongside Kafka. The accepted
[client qualification](rabbitmq-client-qualification.md) pins the first Java
client/broker profile and finite API evidence; adapter implementation remains
separate. Its acknowledged-message
model needs a separate recovery contract, following the accepted
[broker and queue design](brokers-and-logs.md).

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

### Required adapter behaviour

- Bind the broker/vhost, exchange, queue identity, source/epoch and mapping digest
  at initialisation. Queue deletion/recreation, purge, changed bindings or a changed
  target store require an operator stop and reconciliation; names alone do not prove
  continuity. Record who verifies queue and target-store continuity after restart.
  A purge can leave the same named queue and bindings intact. Historical messages before binding are not reconstructed automatically.
- Reserve distinct configured ZooGlass sources/epochs for each adapter. Kafka and
  RabbitMQ must not both allocate identities for the same source/entity stream.
  The first mixed example maps them to separate view contributions, not competing
  copies of the same business event.
- Require exact positive per-entity revisions within ZooGlass's supported integer
  range, stable across retry and all admitted event types. Revisions may have gaps;
  do not infer contiguous progress. Define `latestBySequence` explicitly: an older
  accepted revision may leave current state unchanged. Conflicting content under
  the same source/epoch/entity/revision is a stop condition. If a previously unseen
  older revision falls below the runtime's numerical identity window, leave it
  unresolved and unacknowledged.
- One sole local worker owns one journal and one active delivery episode, with
  prefetch one initially. Restrict consumption of the dedicated queue to this owner
  across hosts. Bound message, header and decoded publication bytes too. Prefetch
  limits delivery count. Save a digest of the mapping-relevant source content,
  exact publication bytes and required-target policy
  before sending. Resolve pending journalled work on restart without waiting for
  that same RabbitMQ delivery to reappear first. This avoids a different redelivery
  occupying the prefetch slot while recovery waits indefinitely.
- Save `committed/sqlite` or `duplicate/alreadyCommitted` and accepted required-field
  evidence before issuing an individual acknowledgement on the current delivery's
  channel. A durable resolved entry allows a matching redelivery to be acknowledged
  without republishing. After a connection loss the old acknowledgement may already
  have succeeded. A replacement can process the next delivery once sole ownership
  and durable resolution are established, even if the resolved message never
  reappears. Use the channel and tag captured for that delivery and acknowledge it
  individually.
- An ambiguous or refused publication remains held across restart; cancel intake
  and retain evidence. Avoid automatic requeue loops. Reconnect can redeliver work,
  so finite retry and poison-message policy must be tested against broker limits.
  No automatic dead-letter-and-ack path counts as successful ZooGlass delivery.
- Admit a queue policy that does not silently discard needed events through TTL,
  overflow, delivery limits or dead lettering. Prefer explicit backpressure/rejection
  of upstream publishers over dropping queued data. Pin version-specific settings
  during qualification; document producer routing and confirm obligations as well
  as consumer obligations. Broker data loss or unverified queue continuity halts
  recovery rather than being hidden by a new sequence.

Like Kafka's first profile, this adapter keeps finite identity/resolution evidence
without automatic pruning and stops when full. RabbitMQ has no Kafka-style replay
cursor to replace discarded identity evidence. A long-running pruning rule requires
a separately proven redelivery boundary; it is not assumed from a broker ack call.
The prototype's durable queue and journal do not provide automatic cross-host
adapter failover or indefinite replay.

## Delivery slices and stop conditions

Plan one design PR, then approximately 6–9 further PRs for both adapters. Deliver
Kafka first, then RabbitMQ, then a mixed-source walkthrough. Each adapter gets an
independent acceptance gate and can ship without waiting for the other.
Re-estimate after client qualification; these are review units, not merge authority.

| Slice                                  | Deliverable and completion gate                                                                                        | Indicative PRs |
| -------------------------------------- | ---------------------------------------------------------------------------------------------------------------------- | -------------- |
| Kafka client and contract              | Pin versions, bounds, ownership and mapping; verify next-position metadata, precision, buffering and consumer recovery | 1              |
| Kafka implementation and acceptance    | Journal, offsets, recovery, real fault proof, three-topic example and guide                                            | 2–3            |
| RabbitMQ client and contract           | Pin versions and queue policies; qualify producer identity, channel lifecycle, prefetch, acknowledgement and recovery  | 1              |
| RabbitMQ implementation and acceptance | Journal, revision mapping, manual acknowledgements, real redelivery proof and guide                                    | 1–2            |
| Mixed-source acceptance                | Independent Kafka and RabbitMQ contributions to one view; recovery walkthrough and supported-profile matrix            | 1–2            |

Stop and reassess an adapter if its client cannot meet the contract, the intended
source cannot supply the admitted order/identity rules, or the sole-owner finite
profile does not fit the first adopter. Do not quietly add distributed ownership
or unbounded retention to make an example fit. Webhooks and CDC are outside this
programme; the selected pair covers two messaging models in the broker category.

## Verification and useful completion

Use independently expected Kafka positions, RabbitMQ logical identities and
acknowledgement observations, ZooGlass receipts and snapshots. Inject failures at observed boundaries. Use prepared ZooGlass JARs;
integration tests must not build them. Pin local Kafka and RabbitMQ fixtures; no paid cloud
setup is needed for the first correctness qualification. A single-broker fixture
does not qualify broker-loss durability. Select broker CI tests where relevant.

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

RabbitMQ acceptance must also cover:

- Crash before local intent, after ZooGlass commit before receipt persistence,
  after saved resolution before ack, and after an ack whose arrival is unknown.
  Assert preserved identity/content and no acknowledgement before required effects.
- Redelivery on a new channel/tag, late callbacks from the old channel, disconnect
  with outstanding work, pending journal recovery while a different delivery is
  available, and a successful old acknowledgement followed by no redelivery.
- Duplicate producer publication, conflicting revision content, out-of-order entity
  revisions inside and below the retained identity window, missing identity and
  revision overflow. Delivery tags cannot pass as IDs.
- Unroutable input, binding creation boundary, an independent existing application
  queue, broker access refusal, queue cancellation and recreation, target-store
  rollback, delivery-limit/timeout policies and oversized messages under prefetch one.
- Journal full, poison input and rejected required targets: no silent skip, ack,
  expired-message success or automatic sequence reassignment.

The mixed example sends order data through Kafka and payment data through RabbitMQ,
using different configured sources. Independently interrupt each path and show
incomplete/stale contributions and correct recovery through existing view interfaces.
There is no cross-broker order or atomic transaction. Have an outside developer run
each adapter and the mixed recovery guide, recording usability findings.

Completion means both upstream adapters have runnable guides, independent failure
evidence and explicit support limits. Distributed Connect workers, automatic
failover, schema registries, arbitrary transforms, compacted-input bootstrap,
partition expansion and unattended journal compaction remain follow-ons. No
Kafka or RabbitMQ downstream adapter or new runtime output facility is included.

## Final upstream acceptance example

PR #258 delivered the RabbitMQ consumer and real-service recovery qualification.
The [mixed-source order guide](../../../examples/mixed-orders/README.md) demonstrates
Kafka orders and RabbitMQ payments contributing independently to one view. Its
[support matrix](../../../examples/mixed-orders/support.md) records integrated
proofs, component tests and remaining deployment assumptions. PR #259 delivered the final example
and independent walkthrough, completing the documented bounded upstream programme.

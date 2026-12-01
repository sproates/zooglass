# Integrating brokers and event logs

Design proposal based on ZooGlass main `299348c`, following the
[application-producer proposal](https://github.com/sproates/zooglass/blob/8e6a2b06c45a029b50249086a472172cff0aa52d/docs/design/integrations/application-producers.md).
No broker connector or combined example has been implemented or verified yet.

An order service publishes status events to a broker. A connector consumes them,
translates them into ZooGlass publications and acknowledges them after resolving
the required outcome. The broker owns message transport and retention; the
connector owns translation and delivery coordination; ZooGlass maintains the view.

A replayable log has positions and checkpoints within ordered partitions. An
acknowledged queue has deliveries that can be accepted or redelivered. Neither
model automatically supplies business revisions, and a delivery handle need not
be a stable identity. These require different integration recipes.

## Admitted source profiles

| Profile | Required contract | ZooGlass mapping |
| --- | --- | --- |
| Partitioned log | Stable log incarnation and record positions, immutable content, all changes for one order remain in one partition in the intended order | Order ID is entity; bounded nonnegative position plus one is sequence; progress untracked. |
| Queue with producer revisions | Immutable content and stable positive per-order revision across event types, preserved on redelivery | Order ID is entity and producer revision is sequence; progress untracked unless contiguous revisions are separately promised. |
| Queue with event IDs only | Stable logical IDs but no business revision | Needs a durable ID-to-publication ledger and an explicit arrival-order policy. Outside the initial latest-order-state recipe. |
| Queue without stable IDs | Redelivery cannot be distinguished from another identical event | Cannot promise duplicate-safe ingestion. Change the producer or accept a weaker application contract. |

Log order must be the intended update order, including repeated appends of the
same logical event. Offset identity deduplicates replay of a record, not a duplicate
business event appended at a newer position. Such an append can overwrite a newer
business status. If that is unacceptable, require producer revisions and a stable
logical identity policy instead of offset-based latest selection. Log order does
not prove business-time order.
Queue revisions must be integers from 1 to 9007199254740991. They allow `latestBySequence` to resist out-of-order redelivery.
Delivery tags, timestamps, UUIDs and hashes are not substitutes for revisions.
Independent producers cannot share a source/entity sequence domain without coordination.

Bind the log source/epoch to a recorded log incarnation and mapping version.
Persist each order's partition binding, or verify an authoritative routing contract.
Repartitioning, log recreation or moving an order between partitions requires
stopping for migration, not comparing unrelated offsets. Existing SQLite source
epochs cannot simply be edited. Zero-based offset 100 maps to sequence 101; reject
positions whose plus-one value exceeds 9007199254740991.

Offsets may skip numbers and interleave entities. They establish neither contiguous
per-entity progress nor a ZooGlass watermark. A consumer checkpoint must not be
translated into a progress control.

## Minimal recipe

Use one local connector, one durable connector journal and one ZooGlass SQLite
instance. There is one outstanding publication globally; any unresolved record
stops all dispatch. This trades availability and throughput for a small recovery
contract. The provider client must maintain its session without automatically
advancing acknowledgements while delivery is blocked.

```mermaid
flowchart LR
    B[Broker or log] -->|Record and source identity| C[Local connector]
    C -->|Immutable envelope and position| J[Durable journal]
    C -->|Publication| Z[ZooGlass with SQLite]
    Z -->|Correlated receipt| C
    C -->|Resolved record only| B
    Z -->|Snapshot and live view| V[Application consumer]
```

Configure view `order-status`, field `order`, type `order.updated` and mode
`latestBySequence`, preserving the order ID through the default entity resolver.
For partition 2, position 100, order `order-42` uses sequence 101. The next record
for a different order does not prove a gap for order-42. For a queue, producer
revision 17 maps to sequence 17 regardless of the current delivery handle.

1. Receive with automatic acknowledgement/checkpoint advancement disabled. Verify
   identity, routing, schema and size against the admitted source profile.
2. Durably store source incarnation, stable record identity, original content or
   its verifiable identity, mapping version, exact translated publication bytes,
   expected target/field outcomes and pending state. Repeated source identity must
   resolve to the same envelope. Never retranslate pending work under new code.
3. Send on `/events`, correlate full identity and require `committed/sqlite` or
   `duplicate/alreadyCommitted`. Also require the expected view/entity and field
   to be accepted. Missing or legacy-null evidence is unresolved under this policy;
   acceptance does not require a value change.
4. Persist resolution in the journal, then acknowledge the current queue delivery
   or advance only the resolved prefix of its log partition. Never advance across
   earlier unresolved work. Record observed acknowledgement/checkpoint progress separately;
   locally resolved effects do not prove that the broker received an acknowledgement.

If ZooGlass commits and the receipt is lost, reset the connection and retry the
journalled bytes. If the connector dies after saving resolution but before broker
acknowledgement, match the redelivery to that resolved entry and acknowledge without
publishing again. A receipt received but not saved requires retrying the original
publication, and can be resolved from the stored envelope before its queue redelivery.
This avoids waiting for one particular redelivery while another occupies prefetch.
No later publication is dispatched while its predecessor's outcome is unresolved.

If the queue acknowledgement succeeded but the connector died before recording
that progress, there may be no redelivery. RabbitMQ does not confirm each consumer
acknowledgement. After reconnect under verified sole ownership, the durable resolved
outcome is sufficient to release the publication block; never wait indefinitely
for acknowledgement proof. Acknowledge only an actual current delivery. Retain the
resolved entry so any redelivery is recognised and acknowledged without republishing.

For logs, reconcile the broker's committed next position with the durable resolved
prefix on restart. A lagging checkpoint can redeliver proven resolved records. A
checkpoint ahead of proven effects requires a halt and reconciliation; do not skip
to it. Restore the journal and broker position consistently rather than treating a
local acknowledgement marker as authoritative.

Resolved journal evidence may outlive ZooGlass's identity window. It is valid only
while the same durable ZooGlass history remains. Database replacement, rollback or
an unknown broker incarnation requires reconciliation, not acknowledgement from
old evidence. Missing/invalid checkpoints must not silently reset to the latest record.

## Preserve the provider's acknowledgement contract

Kafka commits the next position to consume, not the last processed record. Use the
client's next-position metadata for the resolved prefix, including when offsets
have gaps. A rebalance can change ownership, so stop revoked work and do not commit
for a partition no longer owned. See the [Kafka consumer contract](https://kafka.apache.org/42/javadoc/org/apache/kafka/clients/consumer/KafkaConsumer.html).
Kafka now has a [bidirectional adapter proposal](kafka-adapters.md). That proposal
selects a bounded input profile; no Kafka adapter is implemented yet.

RabbitMQ delivery tags belong to a channel. Redelivery after reconnect can have a
new tag: match the application identity and acknowledge the current delivery on
its channel. Cumulative acknowledgements cover earlier outstanding deliveries, so
this baseline uses individual acknowledgements. A redelivery flag is not an event
ID or evidence of ZooGlass application. See [RabbitMQ acknowledgements](https://www.rabbitmq.com/docs/confirms).

The baseline forbids automatic overlapping connector replacement. On assignment
or session loss, stop publishing, preserve pending evidence and quiesce the old
process before an operator restarts the sole owner. Rebalance alone does not fence
its writes to ZooGlass. Providers unable to support this operational model need a
different design. Automated takeover, competing consumers and parallel partitions
require reviewed ownership and checkpoint coordination. Broker transactions do
not make a ZooGlass commit atomic with a broker acknowledgement.

## Failure, retention and bootstrap

Poison input, invalid identity, rejected required targets and permanent errors stop
dispatch with retained evidence. A duplicate returns original outcomes; it cannot
repair a rejected mapping or backfill a new view. Don't dead-letter and acknowledge
as though delivery succeeded. Quarantine/skip is a separate operator decision with
an explicit recorded gap and durable handoff policy. Transient failures use finite
backoff; exhaustion leaves work pending and alerts.

Choose finite journal rows/bytes, publication size, pending age, retry duration,
prefetch/poll buffers and upstream retention assumptions. Stop intake when full;
never acknowledge unrecorded work. Provider validation must account for prefetched
records and acknowledgement/session timeouts. Source retention can expire during
an outage: losing a required record is a recovery failure, not permission to skip.

Define the redelivery/replay horizon before pruning resolved journal entries. If
redelivery cannot be bounded, a finite journal cannot promise indefinite recognition.
The profile must supply an enforceable replay horizon or durable boundary that
can distinguish aged-out records from new ones. If an ID-only queue cannot do
that, do not prune recognition evidence under this contract: stop at the journal
capacity limit and reconcile. Beyond a supported horizon stop for reconciliation. Deliberate replay into a new
view or fresh database is a separate bootstrap operation, not ordinary redelivery.

ZooGlass's identity window is a numerical range per entity, not elapsed time or a
record count. A large position jump can move an entity's floor sharply. An older
publication without journal evidence may receive `outsideRetention`; never assign
it a new sequence as a generic fix. The sole serial dispatcher cannot normally
advance past its own ambiguous publication.

Each distinct source/epoch/order consumes retained stream capacity. Closing an
order or pruning journal rows does not reclaim it. Bound lifetime entities or plan
a rebuild/migration. Check history and payload bounds too. Log compaction, absent
records and tombstones do not automatically delete ZooGlass entities: specify a
business cancellation value or a separate fact/retraction mapping. Initial log
contents may not be a complete snapshot; define a bootstrap boundary before
claiming completeness. An initial state plus concurrent changes needs the database
category's snapshot/handover design.

Protected deployments put the connector beside the loopback operator listener;
do not proxy or expose its port. Keep broker credentials there and use the existing
[protected deployment](../../../zooglass/docs/protected-deployment.md),
[publication](../../../zooglass/docs/publications.md) and
[storage](../../../zooglass/docs/sqlite-storage.md) contracts. Consumers use the
viewer interface. Memory storage cannot meet this durable acknowledgement policy.
Receipt age is not source event age or broker lag. Report those separately, and
log correlation/status/backlog without payloads or credentials.

## Support candidates

Reuse the producer category's proposed small publication client for byte retention,
receipt correlation, target policy and bounded retry. It must not allocate broker
identities or acknowledge upstream. A connector adds a provider-specific position/
acknowledgement owner and durable journal with versioned translation. This boundary
prevents a generic successful publication callback from advancing a whole partition.

A log example and revision-carrying queue example exercise distinct contracts.
Select one provider only after comparing categories. An ID-only queue ledger is a
larger candidate: it must retain assignments across redelivery and explicitly
explain that assigned sequences represent arrival order rather than business time.
The admitted profiles need no new ingestion API, but they do not supply automated
connector fencing or indefinite replay. Assess those gaps before widening scope.

## Verification required

Use a prepared ZooGlass JAR and a real chosen broker. Check independent expected
snapshots, receipts, journal state and source positions. Cover normal delivery;
interleaved entities; offset gaps; conflicting source content; receipt loss after
commit; crashes around journal resolution and upstream acknowledgement; changed
queue delivery tags; successful broker acknowledgement followed by a lost local
progress write (with no redelivery); restart resolving a journalled publication
before queue redelivery; broker checkpoints ahead of or behind journal evidence;
target rejection; journal exhaustion; source retention loss;
routing changes; and assignment loss with no old-owner dispatch continuing.

Seed a later ZooGlass sequence deliberately for the outside-retention negative
case. Verify no acknowledged prefix covers unresolved work and retries preserve
the envelope. Use controlled barriers at crash boundaries rather than timing guesses.
Also verify protected credentials, sole-owner restart and journal horizon handling.
A verified guide needs concrete limits, configuration and results for the chosen
broker/client versions. These combined tests have not run yet.

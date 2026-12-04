# Kafka client selection and first input contract

Accepted in PR #243, 2 December 2026, following the accepted
[Kafka and RabbitMQ programme](kafka-and-rabbitmq-adapters.md). This selects a
standalone Java Kafka adapter and records a finite client API qualification.
It does not deliver the adapter or qualify production deployment, authentication,
end-to-end durability or continuous operation. RabbitMQ remains a separate client
selection and implementation step.

## Decision and its cost

Use Apache `kafka-clients:4.2.2` with the pinned Kafka 4.2.2 broker and Java 25.
The initial PR #243 probe used 4.2.0; this branch updates the same release line
after the December advisory check, with requalification required before acceptance.
These are an exact test pair, not a claim to support every broker version or a recommendation
to ignore later security/maintenance releases. Recheck advisories and supported
versions before accepting a deployable adapter; version changes rerun relevant proof.

| Candidate                   | Finding                                                                                                                                | Decision for this profile                                                                               |
| --------------------------- | -------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------- |
| KafkaJS 2.2.4               | Its public consumer API uses subscriptions/group assignment; no supported manual `assign` entry point was found                        | Do not change the accepted sole-owner profile or use private client internals to accommodate it         |
| Confluent JavaScript 1.11.0 | Native API has manual assignment, cluster/topic IDs and offsets; Node 26/macOS arm64 prebuilt installation returned HTTP 404           | Viable in principle, but requires an additional source-build/ABI qualification path on the current host |
| Apache Java 4.2.0           | Manual assignment, exact long offsets, topic identity, next-position metadata and explicit commits passed the finite real-broker probe | Select for the standalone adapter                                                                       |
| Kafka Connect sink          | Framework-managed task relocation adds an ownership boundary beyond the first adapter                                                  | Defer distributed Connect packaging; do not imply a deployable Connect plugin                           |

The Node binding's numeric offsets alone do not disqualify it. Every Kafka offset
in ZooGlass's admitted range is exactly representable; values beyond that range
must be rejected before arithmetic. The observed packaging issue is more practical:
its pinned README lists Node support through 24, while this project uses Node 26.
A 404 does not prove the library cannot be built from source.

Java avoids a native Kafka binding but cannot directly reuse the Node publication
implementation. Budget a small Java publication boundary as part of Kafka delivery.
It must preserve the existing [publication contract](publication-client.md), not
reimplement reconciliation or introduce a Node subprocess/JVM bridge. Keep Kafka
and its wire client outside the service JAR. Reuse the repository's Java preparation
and testing conventions where possible; do not start a general Java SDK release.

Before accepting that boundary, port independent receipt/target/ambiguity vectors
from the existing client tests: exact numeric JSON, nullable target evidence,
identity mismatch, duplicate/original outcome, rejected field, non-durable memory
response, response size, timeout after send, cancellation and terminal close.
Protected prepared-JAR service tests must show identical required-target decisions
and original-byte retry. These are future adapter acceptance checks, not results
of the Kafka-only probe.

## Initial configuration and admission contract

The implementation should validate one immutable configuration before receiving work.
The proposed first bounds below are finite defaults and upper limits for the first
profile; users can narrow them. They are design choices, not measured capacities.

| Setting             | First bound or rule                                                                                                                           |
| ------------------- | --------------------------------------------------------------------------------------------------------------------------------------------- |
| Broker profile      | Fixed Kafka cluster and topic IDs, standalone adapter, `read_committed`, explicit `assign`                                                    |
| Inventory           | Up to 3 topics and 12 partitions total; fixed topology                                                                                        |
| Sources             | One distinct ZooGlass source/epoch per topic, exclusively owned by this adapter                                                               |
| Input key/value     | Non-null, nonblank strict UTF-8 entity key, unchanged, at most 128 bytes; JSON value at most 32 KiB; no tombstones                            |
| Headers             | At most 16 entries and 4 KiB combined encoded name/value bytes; reject duplicate mapping-relevant names                                       |
| Topic policy        | `cleanup.policy=delete`, `compression.type=uncompressed`, `max.message.bytes=65536`, `max.decompressed.message.bytes=65536`; verify effective settings                                |
| Fetch policy        | `max.poll.records=1`, `max.partition.fetch.bytes=65536`, `fetch.max.bytes=1048576`; paused while awaiting delivery                            |
| Journal             | At most 10,000 retained records and 64 MiB logical evidence, including required policy and reserved receipt/error space; no automatic pruning |
| Active work         | One globally pending publication; finite delivery episodes using the existing client contract's bounds                                        |
| Application streams | Lifetime entity/stream budget checked against ZooGlass configuration, never inferred from current queue depth                                 |

Read broker/topic configuration through an explicitly permitted admin identity
before intake. Refuse if the required settings cannot be established. Configuration
changes and disruptive topic/group administration require a coordinated stop.
Provision dedicated topics with the required policy before their first append.
A current configuration read cannot establish the compression or size of batches
already retained. An existing topic with unknown policy history is outside this
profile, including after a restore.
The implementation must verify its supported header/record byte accounting and reserve
all persisted evidence before accepting a journal entry. Validate actual SQLite
page/disk failure separately from the logical quota.

Fetch limits do not establish a strict process-memory ceiling. The probe deliberately
receives a 64 KiB value despite 4 KiB fetch limits, because Kafka can return a larger
first batch. Require the broker batch limit and uncompressed stored batches together;
recheck observed records before journalling or publication. Bound concurrent broker
fetches/caches and measure a finite worst-admitted burst in the implementation proof.
Do not claim that post-allocation rejection protects against an untrusted administrator
changing topic compression or size limits during a fetch.

The first translator is declarative: map the Kafka key to source entity, select a
configured publication type per topic, and preserve the validated JSON object as
payload. No executable user transforms, schema registry decoding or cross-record
aggregation. Bind mapping version and digest into the journal's immutable configuration.

## Ownership, positions and recovery

The adapter needs three separately named states: broker record received, ZooGlass
outcome durably resolved locally, and Kafka next position observed committed.
Only the second can authorise the third. Polling, translating and TCP send success
cannot advance the checkpoint.

- Validate every broker offset as a nonnegative exact long. An input offset must
  be at most `9007199254740990`, so its plus-one publication sequence is within
  ZooGlass's maximum. A checkpoint may be at most `9007199254740991`. Reject
  negative sentinels and out-of-range metadata before mapping or resuming.
- Persist the original key/value/relevant-header digest, topic/partition/offset,
  mapping identity, exact publication bytes and required-target policy before send.
  Per-entity partition binding remains invariant. Never retranslate pending work.
- With one returned record per poll, use that record's partition entry from
  `ConsumerRecords.nextOffsets()` after local resolution, retaining leader epoch.
  Do not commit the entire map or the consumer's later fetched position. An empty
  poll creates no journal resolution and authorises no checkpoint advancement.
- Offset gaps are valid. Transaction control/aborted records need not appear to
  `read_committed` consumers. ZooGlass progress remains untracked for this profile.
- Pause intake while delivery is pending; preserve bounded client activity and
  close within the configured shutdown deadline. Restart resolves pending work
  before admitting later records. Compare observed checkpoint to the proven local
  prefix; never silently seek past unresolved work or reset to latest.
- Exact topic UUID and cluster identity are observed metadata, not an atomic fence.
  Kafka record delivery and offset commit use topic names in this API. A topic
  can be recreated between an admin check and a commit. Reserve topic deletion,
  recreation, repartitioning, group reset and target-store restoration for coordinated
  adapter downtime and explicit reconciliation. Do not promise race-free detection.
- Exclusive local journal ownership and deployment control prevent overlapping
  publishers. There is no automatic cross-host replacement. Neither group ID nor
  Kafka metadata fences a stale `/events` request to ZooGlass.

An unresolved target outcome leaves the admitted publication pending in the
journal. Unsupported input or a full/unwritable journal stops intake before
publication or checkpoint advancement. Until local admission succeeds, recovery
requires Kafka to retain the input. If its position expires, stop for reconciliation.
An operator may inspect or retry admitted bytes under the original identity.
Restore procedures must reconcile Kafka, the adapter journal and ZooGlass together.

## Observed client evidence

The reproducible [probe and instructions](../../../adapters/kafka/qualification/README.md)
use an isolated single-broker fixture. On 1 December 2026, the prepared probe passed
with Java 25.0.5.0.2 on macOS arm64 and Docker 29.5.2:

- Cluster identity present; deleting/recreating a topic changes its non-zero UUID.
- Explicit assignment and disabled auto-commit: received work reappears before a
  checkpoint; closing and reopening the consumer after checkpoint receives the
  next committed value. These are client lifecycle checks, not killed-process proof.
- Independently authored committed/aborted/committed fixture offsets 0, 2 and 4:
  aborted value is absent from `read_committed`, with next-offset and leader-epoch
  metadata available and preserved through checkpoint readback.
- Pause with a known visible record outstanding, then resume and observe that record.
- Disposable group checkpoints `2147483649` and `9007199254740991` round-trip exactly.
  This does not simulate an enormous populated log or qualify publication admission.
- A 65,536-byte uncompressed value arrives despite 4,096-byte fetch limits; it is
  not committed. This is a negative control against treating fetch limits as hard bounds.
- An unavailable-broker metadata request times out within its finite operation bound.

The client JAR SHA-256 is
`9b022339982a6f054f30fb9d62e56e33e926eecb88447a9284817ba171548216`.
The prepared-artifact manifest records all dependency/class hashes and source identity.
The omitted-pause negative control failed at the expected pending-work assertion.
Nested manifest and symlinked-class-directory preparations were refused before
Docker started. The corrected prepare/run lifecycle left no additional containers
or anonymous volumes after successful qualification.

No ZooGlass build, adapter/service integration, security qualification, multi-broker
failover or throughput measurement ran. Broker fixture setup initially failed due
to missing KRaft settings and then incorrect internal advertised routing; those
fixture errors were corrected before the reproducible passing run.

## Next implementation acceptance

This slice chooses the client and defines the input boundary. It does not satisfy
all programme acceptance by itself. The separate [Java publication boundary](../../../clients/java/README.md)
merged in PR #244. The [local Kafka recovery profile](../../../adapters/kafka/README.md)
delivered the journal and consumer in PR #245, with a real broker and
prepared-service proof. It covers observed commit/process-death recovery, required-field
holds, input limits and checkpoint/policy refusal. It is not final deployment acceptance.

PR #246 delivered a bounded remote broker profile: `SASL_SSL` with `SCRAM-SHA-256`,
one DNS/IPv4 bootstrap, a pinned CA certificate and mandatory hostname verification
for both Admin and consumer. The principal and CA identity are journal-bound;
passwords and the CA file path come from fixed environment variables. The protected
ZooGlass operator connection remains loopback-only. See the [configuration guide](../../../adapters/kafka/README.md#broker-security).
Configuration, certificate-validation and legacy-digest contracts passed. The pinned secure-broker
run refused wrong trust roots, hostname mismatch, incorrect SCRAM credentials and
missing topic-policy permissions. A denied group checkpoint after local resolution
recovered without republishing once permission was restored. This finite proof
is not complete deployment acceptance.

PR #250 delivered [blocked-delivery heap qualification](../../../adapters/kafka/README.md#blocked-delivery-heap-qualification):
the actual driver handles a 192 MiB backlog across twelve partitions under a 64 MiB
heap cap while a controlled endpoint withholds receipts. A retaining-consumer negative
control exhausts the same cap. This is finite local plaintext heap evidence, not a
total process-memory guarantee or multi-broker/TLS memory measurement.

PR #251 delivered [checkpoint interruption evidence](../../../adapters/kafka/README.md#checkpoint-interruption-and-recovery)
for process death before OffsetCommit and after withholding its successful response,
with recovery from retained resolution and no repeat publication.

PR #252 delivered a [coordinated cold-restore proof](../../../adapters/kafka/README.md#coordinated-cold-restore)
from a nonempty aligned target/journal backup and recorded Kafka positions. It
explicitly demonstrates that target-only rollback is not automatically detected.
PR #253 delivered [admission crash and target-refusal evidence](../../../adapters/kafka/README.md#admission-and-target-refusal).
PR #254 delivered [identity and explicit-start evidence](../../../adapters/kafka/README.md#identity-and-explicit-history-boundaries).
This branch adds the [three-source example and recovery walkthrough](../../../examples/kafka-orders/README.md)
and current security-profile qualification, pending acceptance and merge. Revisit this
contract if those tests expose a profile that cannot be enforced. Do not broaden the
support matrix simply because the Kafka-only probe passed.

## Reference contracts

- [Kafka 4.2 consumer API](https://kafka.apache.org/42/javadoc/org/apache/kafka/clients/consumer/KafkaConsumer.html)
- [Kafka consumer configuration](https://kafka.apache.org/42/configuration/consumer-configs/)
- [Kafka topic configuration](https://kafka.apache.org/42/configuration/topic-configs/)
- [KafkaJS consumer API](https://kafka.js.org/docs/consuming)
- [Confluent JavaScript 1.11.0 package](https://www.npmjs.com/package/@confluentinc/kafka-javascript/v/1.11.0)

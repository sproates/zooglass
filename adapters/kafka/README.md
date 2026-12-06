# Kafka input: recovery and secure broker profiles

This implementation consumes a fixed Kafka partition inventory, saves each input in
an owned SQLite journal and publishes its original mapped bytes to ZooGlass. It
advances Kafka's checkpoint only after saving a correlated durable receipt with
accepted evidence for every required field.

This is part of the [accepted adapter programme](../../docs/design/integrations/kafka-and-rabbitmq-adapters.md),
not its final deployment qualification. The local recovery profile is delivered;
a remote broker profile using TLS and SCRAM authentication is also delivered.
The secure broker proof covers trust, authentication and permission refusals.
The blocked-delivery heap qualification below is delivered. Checkpoint interruption
and coordinated cold restoration followed in PRs #251 and #252; pre-commit
process-death and target-refusal evidence followed in PR #253, and identity/explicit-start
continuity in PR #254. PR #255 delivered the three-source example, independent walkthrough
and current security-profile qualification, completing bounded Kafka acceptance. RabbitMQ and downstream delivery are
not implemented here.

## Prepare and test

Java 25, Node 26, Python 3, the OpenSSL CLI and a running Docker service are
needed for the proof.
From the repository root:

```sh
adapters/kafka/prepare.sh
docker pull apache/kafka@sha256:1213eb3943d551e5ed1fca7a4e109001cee35770b66a02a0c37a8964efe09b69
cd workbench
npm run test:kafka
```

Prepare Workbench dependencies and the ZooGlass service JAR separately, following
[contributor setup](../../CONTRIBUTING.md#tests-and-bug-fixes). Tests do not build,
install packages or pull images. The adapter preparation builds the Java client
and shared adapter storage in the same Maven reactor and compares both copied
JARs with the fresh artifacts. Verification checks the current source preparation
and compares each copied class with it. The reactor runs independently of
ZooGlass and requires no locally installed project artifacts.

The Kafka test command runs at most two test files concurrently to bound competing
broker containers and JVM startups on shared CI runners. Each scenario retains its
own finite deadlines and independent assertions.

The proof uses an owned disposable broker and protected real SQLite-backed ZooGlass.
It kills the adapter after observing the runtime commit but before releasing its
receipt, then verifies identical-byte recovery and the independently expected view.
It also exercises aborted transaction gaps, an untouched second partition, held
required-field rejection, explicit retry, checkpoint reset and policy-change refusal.
Pure contract tests cover exact high offsets, quotas, second-process ownership,
transaction rollback and real SQLite page-cap failure. This is not hardware
power-loss or arbitrary broker-failure qualification.

The secure fixture verifies refusal of a wrong trust root, mismatched
hostname, incorrect SCRAM password and missing topic `DESCRIBE_CONFIGS`. With
group `READ` revoked, publication succeeded but its checkpoint was refused. The
durable local resolution survived; restoring permission allowed checkpoint recovery
without another publication. This finite pinned
broker run does not establish multi-broker failover or complete deployment support.
Local certificate checks also reject a mismatched pin, a non-CA or expired certificate,
malformed PEM and multiple certificates. Credential sentinels are checked against
adapter output, fixture output, broker logs and journal files.

### Three-source order walkthrough

The [order example](../../examples/kafka-orders/README.md) includes ready-to-edit
runtime and adapter configurations, staged order/payment/delivery inputs and ordinary
Kafka CLI instructions. Its [acceptance test](../../workbench/test/adapters/kafka-orders.test.ts)
loads those exact files and verifies partial/ready views, stale/fresh delivery status,
interleaved entities and repeated payloads at new Kafka positions. A real lost receipt
then demonstrates same-byte duplicate recovery across adapter death and a same-store
ZooGlass restart. This is finite single-broker correctness evidence, not broker HA
or arbitrary multi-source restoration.

### Admission and target refusal

The [journal crash proof](src/test/java/io/zooglass/kafka/journal/AdmissionCrashTest.java)
pauses a child JVM inside the real admission transaction after inserting an entry,
binding its entity and charging quota, but before commit. A separate connection
still sees the original committed state. After forcibly killing the child, reopening
shows no admitted entry, binding or quota charge; the same publication can be admitted
normally. A connection-local test trigger supplies the observed boundary without
adding a production fault hook. This is process-death evidence, not hardware
power-loss qualification.

The [adapter refusal proof](../../workbench/test/adapters/kafka-refusals.test.ts)
uses real Kafka and ZooGlass to check four cases:

- A full record quota stops before publishing the next input and leaves its Kafka
  checkpoint unchanged. There is no reserved journal entry for that refused input;
  recovery still depends on Kafka retention. This does not provide automatic pruning.
- A memory-backed target can apply an event, but its receipt cannot authorise a
  durable Kafka checkpoint. The adapter saves a hold and does not consume the next input.
- A SQLite target can commit an event while a required field is absent from its
  evidence. The adapter likewise holds the input without advancing Kafka.
- A formerly valid operator credential is removed by restarting the same target
  store and endpoint with a different token. The adapter records `ACCESS_REFUSED`,
  preserving its prior checkpoint and pending publication bytes. After restoring
  access, ordinary `run` still refuses the hold; explicit `retry` publishes those
  same bytes and advances only after the required durable receipt arrives.

The last case qualifies configured credential rotation/removal across restart,
not hot policy revocation. Existing journal contracts cover the other byte, stream,
receipt and SQLite-full limits; this proof connects record capacity and receipt
refusals to actual broker checkpoint behaviour. Neither a changed view nor a
successful connection alone grants checkpoint authority.

### Identity and explicit history boundaries

The [continuity proof](../../workbench/test/adapters/kafka-continuity.test.ts) runs
the actual adapter against a disposable Kafka broker and SQLite-backed ZooGlass:

- A deleted and recreated topic has a different UUID. Even after deliberately
  restoring the old group offsets and leader epochs on the replacement topic, the original
  adapter refuses it without changing its journal or publishing more data.
- Changing the configured mapping version and event type refuses the existing
  journal. Restoring the original mapping resumes the retained input.
- An entity already bound to partition 0 is then produced on partition 1. Admission
  refuses it before publication; the original binding, journal and checkpoints stay
  unchanged across repeated attempts.
- An explicit start at offset 4 omits the earlier retained record at offset 0. Only
  the record at 4 reaches ZooGlass, with publication sequence 5; a later empty run
  neither backfills the omitted input nor checkpoints the trailing transaction marker.

These are stopped-run identity checks, not atomic fencing against concurrent broker
administration. A nonzero start is an explicit incomplete-history boundary; it does
not establish that a resulting view contains all prior business facts.

The test-only broker fixture allows up to five seconds for newly created topic
metadata to become visible. It retries only unknown-topic responses; other errors
fail immediately. Topic identity and continuity assertions remain unchanged.

### Checkpoint interruption and recovery

The [checkpoint proof](../../workbench/test/adapters/kafka-checkpoint.test.ts) uses
real Kafka, the actual adapter process and protected SQLite-backed ZooGlass. A
bounded test-only plaintext relay advertises itself as Kafka's external endpoint,
so coordinator discovery cannot bypass the injected failure. It either withholds
an OffsetCommit request after local resolution, or forwards that request and
withholds its correlated reply. Further commit retries remain blocked.

The test kills the adapter at the observed boundary. In both cases, the journal
contains the runtime's committed receipt but still records the old observed Kafka
position. An independent broker query distinguishes an uncommitted checkpoint from
one whose successful reply was lost. After restart, the adapter reconciles to the
proven position without another ZooGlass publication; the saved receipt and expected
view are unchanged. A trailing transaction-control marker grants no extra checkpoint.

This is local single-broker plaintext protocol-interruption evidence, not TLS
interruption, broker failover or hardware power-loss qualification. Older-store
restoration requires the coordinated procedure below: a saved receipt cannot prove
that ZooGlass's current store has not been replaced with an older copy.

### Coordinated cold restore

**Restoring ZooGlass alone is unsafe.** The current journal and Kafka checkpoint
can still agree after target effects have been rolled back. Ordinary `run` may
succeed without replaying anything, leaving an old view. The continuity declaration
is an operator responsibility, not an automatic restoration detector.

The [cold-restore proof](../../workbench/test/adapters/kafka-restore.test.ts) qualifies
one stopped, aligned backup of a nonempty SQLite target and its journal. The fixture
uses one source, `latestBySequence`, two partitions and retained transactional Kafka
history. It rolls back from sequence 5 to an earlier proven sequence 1 boundary,
then reconstructs the exact original payload and publication identity. It is a
correctness example, not a backup utility or arbitrary multi-source disaster-recovery
guarantee.

1. Fence every adapter and other writer sharing the target, on every host. Keep
   viewers disconnected throughout rollback and replay. Finish pending work; take
   this kind of backup only when the journal has no pending or held entry and every
   broker checkpoint exactly matches its observed, resolved position. Verify the
   target view contains the effects at that boundary.
2. Close ZooGlass and all journal owners cleanly. Preserve the **matching complete
   stopped target and journal**, adapter/runtime configuration, cluster and topic
   identities, and every partition's offset and leader epoch. Record file hashes
   and the verified boundary together. Do not file-copy an active SQLite database,
   even together with its WAL. This cold-only recipe requires cleanly closed stores
   and absent WAL/SHM/rollback sidecars; online-backup procedures are outside this proof.
3. Before recovery, verify backup integrity, unchanged configuration/ownership and
   topic identity/policies. Confirm Kafka retains the original history from every
   saved position. If evidence or retained history is missing, stop for a separate
   rebuild plan. Do not manufacture a new epoch, skip an offset or edit journal rows.
4. Preserve current stopped stores separately for investigation. Restore the paired
   target and journal while all writers remain fenced. Preserve the existing local
   `owner.lock`; do not replace a lock beneath any possible running process. A partial
   restore is not a safe point to restart.
5. With broker-administrator authority, reset the group's complete partition vector
   to the recorded backup boundary, preserving recorded leader epochs where present,
   and independently verify every readback. This explicitly authorised, offline
   restoration is the exception to normal checkpoint progression. It does not make
   arbitrary group resets safe. Do not run `init` against a restored journal.
6. Start the same target configuration and run the adapter normally with the same
   mapping, source, epoch and required-target policy. Check actual retained positions
   and receipts, expected view data, and final broker/journal agreement before
   returning viewers and other writers to service.

The proof includes three negative cases: target-only restoration silently leaves the
older view; restoring the matching journal with Kafka still ahead refuses intake;
and a recorded boundary outside retained Kafka history refuses replay. Only the aligned reset and replay reconstruct the later value; replay uses
byte-identical publications. The earlier journal receipt is preserved. New receipt
timestamps and delivery chronology need not match the original run.

This procedure cannot roll back effects already consumed by external systems.
Time-dependent views and other writers need their own coordinated recovery evidence;
this fixture does not establish their reconstruction semantics. It does not qualify
hardware power-loss backups, broker data loss or cross-host fencing.

### Blocked-delivery heap qualification

The [memory proof](../../workbench/test/adapters/kafka-memory.test.ts) populates three topics and twelve partitions with 6,144 valid,
uncompressed 32 KiB values: 192 MiB of payload, independently observed at Kafka.
The actual adapter driver runs with a 64 MiB Java heap and production retry settings
against a controlled WebSocket endpoint that accepts publications but withholds all
receipts. This isolates delivery backpressure; it does not claim a ZooGlass outcome.
The adjacent recovery proof above exercises the real runtime.

The driver must survive the complete retry episode, send identical bytes on each
attempt, retain exactly one held journal entry, leave all twelve checkpoints at zero
and release its resources. The [test-only process probe](src/test/java/io/zooglass/kafka/BlockedMemoryProbe.java)
records sampled peak heap use and elapsed time.
A separate negative control uses the same configured Kafka consumer and heap cap but
retains fetched values without receipt gating. It must demonstrate actual retention
and then fail specifically with heap exhaustion. This checks that the workload can
expose accumulation; it does not imply that removing `pause()` alone would leak.

This is a finite heap qualification for the pinned client and admitted input profile,
not a total process-memory bound or a minimum deployment RAM recommendation. Native
buffers, threads, JVM metadata and TLS add memory outside the Java heap. The memory
fixture uses one local plaintext broker; it does not measure multi-broker or TLS
memory overhead. Keep the topic policies and inventory limits in place: Kafka fetch
limits alone are not hard caps for an oversized first batch. The driver makes no
further polls during synchronous receipt delivery, in addition to pausing assignment.

## Security maintenance

The current profile pins Kafka broker and Java client 4.2.2. The initial 4.2.0
qualification remains historical evidence; version changes require requalification.
Use maintained broker/client versions and check advisories before deployment.

The [Apache advisory list](https://kafka.apache.org/cve-list.html) identifies
compressed-record allocation and request-parsing vulnerabilities affecting 4.2.0.
The 4.2.2 update also requires a bounded `max.decompressed.message.bytes`; the
adapter checks the effective topic value is `65536` before intake and checkpointing.
`compression.type=uncompressed` and wire-size limits alone do not prevent a producer
from sending a harmful compressed request. These checks do not audit the broker
binary, patch existing log contents or fence concurrent configuration changes.
Provision the bound before accepting producer traffic, including a broker default
for topics outside this adapter's inventory. Keep producer and administrative
permissions restricted. Byte-array deserialization excludes the ListSerde/Streams
paths; it does not eliminate broker protocol exposure.

The pinned image bundles Temurin 21.0.12. Our fixtures and adapter commands disable
Base64 intrinsics using `-XX:-UseBASE64Intrinsics`, following the
[Apache JDK advisory](https://kafka.apache.org/blog/2026/11/19/mitigating-cve-2026-114938-java4shell-in-apache-kafka-deployments/).
Use a patched JDK or retain that workaround on affected x86 hosts; ARM64 is not
affected. Preserve existing JAAS options when adding the flag to `KAFKA_OPTS`.
This finite profile is not a blanket dependency or deployment security guarantee.

## Configure a run

Copy [config.example.json](config.example.json) outside the checkout. Replace the
cluster ID, topic UUID and complete partition inventory with observed broker values.
Configure the matching source, epoch, publication type, view and required field in
ZooGlass. The Kafka key becomes the entity ID in every required view; this first
mapping does not support a different target entity ID.

Provision dedicated topics with these policies **before their first append**:
`cleanup.policy=delete`, `compression.type=uncompressed`, `max.message.bytes=65536`, `max.decompressed.message.bytes=65536`.
A current configuration read cannot prove historic policy compliance. Do not use a
topic whose earlier compression, size or retention policy is unknown.

One adapter exclusively owns each declared ZooGlass source/epoch and Kafka group.
Each entity must remain in one partition of its source topic. Deployments must
prevent a second host or copied journal from publishing under the same ownership.
The local file lock does not provide distributed fencing. Set `maxStreams` within
the lifetime stream capacity reserved for these sources in ZooGlass.

The `continuityDeclaration` is an operator attestation, not an automatic detector of
store restoration. Confirm continuity of Kafka, this journal and ZooGlass together
before every run. A matching address or configuration cannot prove that an older
SQLite store has not replaced the original. Stop for reconciliation when uncertain.

### Broker security

For a remote broker, add this fragment to the configuration, replacing the example
principal and fingerprint with the provisioned values:

```json
{
  "bootstrap": "kafka.example.net:9093",
  "brokerSecurity": {
    "protocol": "SASL_SSL",
    "mechanism": "SCRAM-SHA-256",
    "principal": "zooglass-input",
    "caSha256": "<64 lowercase hexadecimal characters>"
  }
}
```

Configure exactly one DNS name or IPv4 bootstrap address with an explicit port.
IPv6 and comma-separated bootstrap lists are outside this profile. Kafka discovers
the remaining advertised endpoints; keep those endpoints under the broker
operator's control and give each a certificate valid for its advertised name or IP.
Both the Admin client and consumer use the same principal, pinned trust certificate
and mandatory hostname verification. Only `SASL_SSL` with `SCRAM-SHA-256` is accepted;
there is no arbitrary Kafka-property or JAAS configuration passthrough.

Supply secrets through the fixed environment variables `ZOOGLASS_KAFKA_PASSWORD`
and `ZOOGLASS_KAFKA_CA_FILE`. Passwords must be nonempty, contain no control
characters and fit within 4,096 Java string characters. The latter variable must
be an absolute path to one PEM CA
certificate, at most 64 KiB. The certificate must be currently valid and have CA
constraints. `caSha256` is the SHA-256 of its DER encoding, not of the PEM file:

```sh
openssl x509 -in /absolute/kafka-ca.pem -outform DER | openssl dgst -sha256
```

Provision the SCRAM principal separately. Scope its permissions to `DESCRIBE` on
the cluster, `READ` and `DESCRIBE_CONFIGS` on each configured topic, and `READ` on
the configured consumer group. `READ` also permits description of that resource.
The security fixture additionally keeps explicit group `DESCRIBE` while revoking
group `READ` to test checkpoint denial. Topic creation, policy changes and producer
permissions belong to separate administration; the adapter does not need them.

The principal, protocol, mechanism and CA fingerprint are part of the journal's
immutable configuration. Passwords and certificate paths are not. Rotate a password
between stopped runs without changing the journal identity; moving the same pinned
CA certificate to another file likewise preserves it. Changing the principal, CA,
bootstrap or security profile requires coordinated reconciliation. Neither process
restart nor a new credential establishes continuity of the three stores.

Omitting `brokerSecurity` preserves the existing local profile and its journal
digest. That profile accepts only a `127.0.0.1` bootstrap and uses plaintext;
the restriction does not fence Kafka's advertised endpoints. Keep all such endpoints
local and controlled. In either broker profile, ZooGlass remains on its protected
loopback operator endpoint; remote Kafka support does not expose `/events`.

### Start the adapter

Supply the protected local operator bearer through `ZOOGLASS_OPERATOR_TOKEN`. From
`adapters/kafka`, run the prepared classes (use `;` as the classpath separator on Windows):

```sh
java -XX:-UseBASE64Intrinsics --enable-native-access=ALL-UNNAMED -cp 'target/classes:target/dependency/*' \
  io.zooglass.kafka.KafkaInput init /absolute/config.json /absolute/journal 1
java -XX:-UseBASE64Intrinsics --enable-native-access=ALL-UNNAMED -cp 'target/classes:target/dependency/*' \
  io.zooglass.kafka.KafkaInput run /absolute/config.json /absolute/journal 100
```

`init` requires absent broker checkpoints and a new journal database. It saves the
chosen starting positions before confirming them at Kafka. Starting later than the
beginning deliberately excludes earlier history. An interrupted initialisation can
require explicit reconciliation; ordinary `run` never chooses a new starting point.
Keep the journal directory, database and `owner.lock` together. Do not delete or
replace the lock file, copy an active journal or edit its tables.

`run` first reconciles every partition and resumes any pending publication from its
saved bytes. It then accepts at most the specified number of new records (1–1,000),
with a 60-second intake-start budget and a five-second idle window. Neither is a
claim that the CLI finishes within 60 seconds: startup, pending recovery, the final
delivery and bounded broker calls can extend that time. An empty poll cannot grant
checkpoint authority and does not prove the topic is exhausted.

## Holds and recovery

A missing, non-durable or rejected required outcome leaves a durable hold. Ordinary
`run` refuses to dispatch a held publication. Inspect the journal read-only:

```sh
sqlite3 /absolute/journal/journal.sqlite \
  'SELECT topic,shard,record_offset,state,reason FROM entries ORDER BY topic,shard,record_offset;'
```

The saved `receipt` contains bounded target evidence when one was received. Receipt
and publication columns can contain application data; protect access to the journal.
After correcting the cause and confirming continuity, use `retry` with the same
arguments as `run`. It retries the exact original publication and policy, and
replaces the previous bounded hold diagnostic. It cannot skip a record or repair
uncertainty with a new identity. A changed mapping, target policy, continuity
declaration or journal bound requires reconciliation, not editing the file in place.

A Kafka checkpoint behind locally resolved work can be confirmed forward only from
retained proven boundaries. Missing, unknown, ahead-of-proof or regressed observed
checkpoints stop the adapter. Topic recreation, topology changes, resets and store
restores require coordinated downtime. Administrative metadata checks are not an
atomic fence against a concurrent topic replacement.

## Bounds

The first profile accepts up to three topics and twelve partitions, one global
outstanding publication and no automatic rebalance. Keys are nonblank strict UTF-8,
unchanged and at most 128 bytes. Values are JSON objects of at most 32 KiB. Null
values, duplicate headers, null header values, more than sixteen headers or more
than 4 KiB of header names/values stop intake. Header names containing U+FFFD are
conservatively refused because the Kafka API cannot distinguish a genuine replacement
character from malformed wire UTF-8 that it has already decoded.

Input offsets must be within `0..9007199254740990`; publication sequence is offset
plus one. The selected record's `nextOffsets()` entry supplies the checkpoint and
leader epoch. Transaction-control and aborted records are valid gaps. Empty polls
never advance that checkpoint, and no watermarks are inferred from offsets.

The journal retains at most 10,000 entries and 64 MiB of logical evidence, reserving
receipt and diagnostic space before admission. It also bounds lifetime entity
bindings. Full capacity stops intake; there is no automatic pruning. Logical quota
is distinct from SQLite page/disk capacity. A failure before admission does not
promise a local hold: recovery still depends on Kafka retaining that input.

## Source map

```mermaid
flowchart LR
    config["AdapterConfig.java"] -->|"immutable declarations"| driver["KafkaInput.java"]
    config -->|"principal and CA identity"| security["BrokerSecurity.java"]
    security -->|"environment credentials / TLS settings"| broker["Broker.java"]
    driver -->|"assignment / metadata / checkpoints"| broker
    driver -->|"one raw record"| mapping["InputMapping.java"]
    mapping -->|"original publication and policy"| journal["journal/Journal.java"]
    driver -->|"intent / resolution / observation"| journal
    journal -->|"atomic durable operations"| db["adapters/storage/JournalDatabase.java"]
    journal -->|"format and identity"| schema["journal/JournalSchema.java"]
    journal -->|"bounded policy encoding"| policy["adapters/storage/TargetPolicy.java"]
    driver -->|"immutable bytes / correlated receipts"| client["clients/java"]
```

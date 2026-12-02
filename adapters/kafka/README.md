# Kafka input: local recovery profile

This implementation consumes a fixed Kafka partition inventory, saves each input in
an owned SQLite journal and publishes its original mapped bytes to ZooGlass. It
advances Kafka's checkpoint only after saving a correlated durable receipt with
accepted evidence for every required field.

This is the local correctness slice of the [accepted adapter programme](../../docs/design/integrations/kafka-and-rabbitmq-adapters.md),
not its final deployment qualification. The broker must be local, with all advertised
endpoints under the operator's control. The configured bootstrap address is restricted
to loopback; this does not fence Kafka's advertised endpoints. Remote TLS, SASL,
ACL refusal checks, a measured blocked-fetch memory envelope and the full operator
walkthrough remain required. RabbitMQ and downstream delivery are not implemented here.

## Prepare and test

Java 25, Node 26, Python 3 and a running Docker service are needed for the proof.
From the repository root:

```sh
adapters/kafka/prepare.sh
docker pull apache/kafka@sha256:9516fb7634bad307d17c33b589fde9023003b0cb761374f500002b980a3149b9
cd workbench
npm run test:kafka
```

Prepare Workbench dependencies and the ZooGlass service JAR separately, following
[contributor setup](../../CONTRIBUTING.md#tests-and-bug-fixes). Tests do not build,
install packages or pull images. The adapter preparation builds its Java client in
the same Maven reactor and compares the copied client JAR with the fresh artifact;
it never installs snapshots into the local Maven repository or builds ZooGlass.
Verification also checks the current Java-client source preparation and compares
every copied client class with it, so a later client edit cannot silently reuse an
older dependency.

The proof uses an owned disposable broker and protected real SQLite-backed ZooGlass.
It kills the adapter after observing the runtime commit but before releasing its
receipt, then verifies identical-byte recovery and the independently expected view.
It also exercises aborted transaction gaps, an untouched second partition, held
required-field rejection, explicit retry, checkpoint reset and policy-change refusal.
Pure contract tests cover exact high offsets, quotas, second-process ownership,
transaction rollback and real SQLite page-cap failure. This is not hardware
power-loss or arbitrary broker-failure qualification.

## Configure a local run

Copy [config.example.json](config.example.json) outside the checkout. Replace the
cluster ID, topic UUID and complete partition inventory with observed broker values.
Configure the matching source, epoch, publication type, view and required field in
ZooGlass. The Kafka key becomes the entity ID in every required view; this first
mapping does not support a different target entity ID.

Provision dedicated topics with these policies **before their first append**:
`cleanup.policy=delete`, `compression.type=uncompressed`, `max.message.bytes=65536`.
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

Supply the protected local operator bearer through `ZOOGLASS_OPERATOR_TOKEN`. From
`adapters/kafka`, run the prepared classes (use `;` as the classpath separator on Windows):

```sh
java --enable-native-access=ALL-UNNAMED -cp 'target/classes:target/dependency/*' \
  io.zooglass.kafka.KafkaInput init /absolute/config.json /absolute/journal 1
java --enable-native-access=ALL-UNNAMED -cp 'target/classes:target/dependency/*' \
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
    driver -->|"assignment / metadata / checkpoints"| broker["Broker.java"]
    driver -->|"one raw record"| mapping["InputMapping.java"]
    mapping -->|"original publication and policy"| journal["journal/Journal.java"]
    driver -->|"intent / resolution / observation"| journal
    journal -->|"atomic durable operations"| db["journal/JournalDatabase.java"]
    journal -->|"format and identity"| schema["journal/JournalSchema.java"]
    journal -->|"bounded policy encoding"| policy["journal/TargetPolicy.java"]
    driver -->|"immutable bytes / correlated receipts"| client["clients/java"]
```

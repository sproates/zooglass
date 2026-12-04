# Orders from three Kafka sources

An order, a payment and a delivery can arrive independently. ZooGlass combines
those contributions into an order view without asking the application to wait for
all three services. This example shows both partial and ready views, a stale delivery
contribution, and recovery when ZooGlass commits but the adapter loses its receipt.

The example uses three dedicated single-partition topics, two order IDs, one adapter
journal and a separate SQLite-backed ZooGlass store. It uses `latestBySequence`
for each field and explicitly publishes partial views. Delivery freshness is based
on receipt age, with a short 15-second threshold for demonstration. `ready` means
all configured contributions are present; it does not mean they are fresh or that
fulfilment is authorised. Business actions remain the consumer's responsibility.

## Run the qualification walkthrough

Use Java 25, Node 26, Python 3, OpenSSL and a running Docker service. Have a prepared
ZooGlass JAR at `zooglass/target/zooglass.jar`; follow the repository's
[build instructions](../../README.md) separately if it is missing. The test never
builds ZooGlass, downloads dependencies or pulls images.

From the repository root, prepare the adapter and pinned broker using the
[Kafka preparation commands](../../adapters/kafka/README.md#prepare-and-test).
Then run:

```sh
cd workbench
node --import tsx --test test/adapters/kafka-orders.test.ts
```

The command loads this directory's three JSON files, substitutes environmental
values (ports, credentials and observed broker identities), and creates isolated
broker, journal and target state. It verifies separately authored expected offsets,
receipts and snapshots. It also uses a qualification-only WebSocket relay to hold
an actual committed receipt, kills the adapter at that observed boundary, restarts
ZooGlass with the same SQLite store, and checks recovery using identical saved bytes.
The expected receipt is `duplicate/alreadyCommitted`; only then may the checkpoint
advance. The relay does not fabricate receipts and is not a deployment proxy.

A passing test prints the named three-source recovery case. Allow up to four minutes
on a shared runner; a typical local run is much shorter. Normal success or failure
cleans up owned resources. Abrupt termination can leave Docker containers labelled
`zooglass.task=kafka-input-test`; inspect ownership before removing anything.
No human contributor usability study or broker-HA qualification is implied.

## Configure your own local example

Use the [qualified Kafka profile](../../adapters/kafka/README.md), including its
current broker/client versions, bounded decompression policy and Java mitigation.
The following commands assume Kafka's CLI scripts are in `KAFKA_BIN`, and a local
plaintext broker is available at `127.0.0.1:19092`. Remote brokers require the
[TLS/SCRAM profile](../../adapters/kafka/README.md#broker-security); add the appropriate
Kafka client properties to administrative and producer commands too.

Create fresh topics on an owned development broker. Do not repurpose topics whose
history or ownership you have not established:

```sh
for topic in orders payments deliveries; do
  "$KAFKA_BIN/kafka-topics.sh" --bootstrap-server 127.0.0.1:19092 \
    --create --topic "$topic" --partitions 1 --replication-factor 1 \
    --config cleanup.policy=delete --config compression.type=uncompressed \
    --config max.message.bytes=65536 --config max.decompressed.message.bytes=65536
done
"$KAFKA_BIN/kafka-cluster.sh" cluster-id --bootstrap-server 127.0.0.1:19092
"$KAFKA_BIN/kafka-topics.sh" --bootstrap-server 127.0.0.1:19092 --describe
```

Copy `adapter.example.json` to a private working directory. Replace `clusterId`
with the observed cluster ID and each `topicId` with that topic's reported `TopicId`.
Keep the sources, epochs, event types and required fields aligned with
`zooglass.json`. Use a new group with no checkpoints. Keep the entire configuration
unchanged once its journal exists; changing the mapping is a reconciliation decision.
The declared starts at zero are part of that durable identity.

Start ZooGlass with [protected deployment](../../zooglass/docs/protected-deployment.md),
this directory's `zooglass.json`, and a new service database:

```sh
java -XX:-UseBASE64Intrinsics -jar zooglass/target/zooglass.jar \
  --spring.config.additional-location=file:/absolute/path/protected.properties \
  --zooglass.config=file:/absolute/path/zooglass/examples/kafka-orders/zooglass.json \
  --zooglass.database=/absolute/path/order-view.sqlite
```

Set the operator port to `8081` in the protected properties, matching `origin` in
the adapter configuration. Provide `ZOOGLASS_OPERATOR_TOKEN` through the environment,
matching the service operator token; never put it in JSON or Git. The public HTTPS
viewer listener uses its separate viewer credentials and trusted CA.

From the repository root, on macOS/Linux:

```sh
export EXAMPLE_CONFIG=/absolute/path/adapter.json
export EXAMPLE_JOURNAL=/absolute/path/order-journal
export ADAPTER_CP='adapters/kafka/target/classes:adapters/kafka/target/dependency/*'
java -XX:-UseBASE64Intrinsics --enable-native-access=ALL-UNNAMED -cp "$ADAPTER_CP" \
  io.zooglass.kafka.KafkaInput init "$EXAMPLE_CONFIG" "$EXAMPLE_JOURNAL" 1
```

Windows uses `;` as the classpath separator. `init` is only for a fresh group/journal;
ordinary recovery uses `run`, never reinitialisation. Preserve the broker history,
journal and target database together. Neither the journal nor its finite identity
window is an indefinitely retained event archive.

## Observe the progression

The nine entries in `inputs.json` are staged in this order. Topic offsets below
assume these fresh single-partition topics and no other writers. There is no global
Kafka ordering across topics; send one stage and complete its adapter run before
observing the next.

| Index | Topic      | Order | Status     | Offset | Publication sequence |
| ----- | ---------- | ----- | ---------- | ------ | -------------------- |
| 0     | orders     | A     | placed     | 0      | 1                    |
| 1     | orders     | B     | placed     | 1      | 2                    |
| 2     | payments   | A     | paid       | 0      | 1                    |
| 3     | deliveries | A     | packed     | 0      | 1                    |
| 4     | orders     | A     | placed     | 2      | 3                    |
| 5     | deliveries | A     | in_transit | 1      | 2                    |
| 6     | deliveries | A     | in_transit | 2      | 3                    |
| 7     | payments   | B     | paid       | 1      | 2                    |
| 8     | deliveries | B     | packed     | 3      | 4                    |

For example, publish entry 0 with its entity key, then run one adapter record:

```sh
python3 -c 'import json; x=json.load(open("examples/kafka-orders/inputs.json"))[0]; print(x["entity"]+":"+json.dumps(x["payload"]))' |
  "$KAFKA_BIN/kafka-console-producer.sh" --bootstrap-server 127.0.0.1:19092 \
    --topic orders --property parse.key=true --property key.separator=: \
    --producer-property compression.type=none
java -XX:-UseBASE64Intrinsics --enable-native-access=ALL-UNNAMED -cp "$ADAPTER_CP" \
  io.zooglass.kafka.KafkaInput run "$EXAMPLE_CONFIG" "$EXAMPLE_JOURNAL" 1
```

For each later entry, change the index and `--topic` using the table. Keep each
entity in its topic's original partition. Inspect the configured group with
`kafka-consumer-groups.sh --bootstrap-server 127.0.0.1:19092 --describe --group zooglass-order-example`.
A checkpoint is the next position, so the final positions are orders=3, payments=2,
deliveries=4. It advances only after accepted durable evidence for that source's
required target field, not after the whole view becomes ready.

Read `/views/orders/A` and `/views/orders/B` from the protected HTTPS viewer
listener using its trusted CA and a permitted viewer bearer token. The first A
snapshot contains only `data.order`, with `status.publication=partial` and
`status.missingFields=["delivery","payment"]`. After entry 3, A has all three
fields and becomes `ready`; B is still partial. Entry 4 repeats A's business payload,
but its new offset produces sequence 3 and a new `committed` receipt. This adapter
does not deduplicate business events at different Kafka positions.

Pause after entry 4 until `status.fields.delivery.freshness` is `stale`. Existing
data remains visible. Entry 5 refreshes that contribution. Entry 6 repeats its
payload at a new position and refreshes it again; retrying the _same_ publication
after receipt loss does not manufacture a fresh business update. The final views
have A in transit and B packed, both paid and placed. Freshness can subsequently
expire again even while publication status remains `ready`.

## Recover without changing identity

Stop the adapter before administering either store. Restart ZooGlass against the
same SQLite file and configuration, then run the adapter against the same journal.
Pending work reuses saved bytes; resolved work can reconcile checkpoints without
republishing. An actual unresolved/held result requires inspecting the cause and
explicit `retry` after it is corrected, as described in the
[adapter recovery guide](../../adapters/kafka/README.md). Merely restarting does
not release a durable hold.

For a repeatable lost-receipt recovery exercise, run the qualification command
above. Manual process killing alone cannot reliably select the commit-before-receipt
boundary. Never delete a journal, reset a group, rotate source epochs or allocate
new sequences to conceal an uncertain outcome. The existing
[cold-restore recipe](../../adapters/kafka/README.md#coordinated-cold-restore) is a
separate bounded recovery procedure; this example does not qualify arbitrary
multi-source backups, broker data loss or cross-host adapter failover.

## Qualification record

On 4 December 2026, the Kafka 4.2.2 profile passed all 21 adapter tests and its
separate client API probe. An independent reviewer followed this guide at commit
`08620e9`: the recovery command passed in 45.8 seconds, and a separate fresh
ordinary-CLI walkthrough passed in 22 seconds. The latter created and inspected
topics, populated a copied configuration, used the console producer and adapter
CLI, and checked viewer snapshots through stages 0–4, reaching checkpoints
orders=3/payments=1/deliveries=1. Disposable TLS/policy infrastructure was supplied
for the walkthrough; production authentication deployment was not reassessed.
This is reviewer execution evidence, not a human contributor usability study.

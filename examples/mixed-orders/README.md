# Orders from Kafka, payments from RabbitMQ

Two independent systems contribute to the same order view. Kafka carries order
updates; RabbitMQ carries payments. ZooGlass publishes the available fields and
identifies what is missing or stale. Neither adapter waits for the other source
before recording its own accepted contribution.

The [support and evidence matrix](support.md) records what each proof establishes.

This example has two entities, `A` and `B`, two adapter journals and one SQLite
ZooGlass store. It makes no cross-broker ordering or atomic transaction promise.
`ready` means both configured contributions are present; payment freshness is a
separate status, and business decisions remain the application's responsibility.

## Run the recovery walkthrough

Use Java 25, Node 26, Python 3, OpenSSL and Docker. Prepare ZooGlass separately at
`zooglass/target/zooglass.jar` using the repository build instructions, and prepare
both adapters and pinned broker images using the
[Kafka guide](../../adapters/kafka/README.md#prepare-and-test) and
[RabbitMQ guide](../../adapters/rabbitmq/README.md#prepare-and-verify). The exact RabbitMQ
image pull command is in the [client qualification setup](../../adapters/rabbitmq/qualification/README.md).
Then, from the repository root:

```sh
cd workbench
npm ci
npm run test:mixed
```

The test consumes the JSON files in this directory. For RabbitMQ it substitutes
only the host, ports, cluster name, operator origin, continuity declarations and CA
fingerprint; the declared vhost, exchange, queue, routing key, TLS profile, principal,
mapping and limits are exercised unchanged. Kafka substitutes bootstrap addresses,
cluster/topic identities, group and operator origin. Credentials come from the
disposable fixture environment. It runs both actual adapter CLIs against
real local brokers and a protected ZooGlass service. It never builds ZooGlass,
compiles Java, downloads dependencies or pulls images. `ZOOGLASS_PREPARED_SERVICE`
may identify an existing service directory containing `target/zooglass.jar`.

The walkthrough holds actual committed receipts using test-only WebSocket relays,
kills each adapter at that observed boundary, and checks the other source can still
make progress. It restarts the same target store and verifies byte-identical replay,
`duplicate/alreadyCommitted` receipts, Kafka checkpoint movement and RabbitMQ queue
state. The relays never invent receipts and are not deployment proxies.

Snapshots, source sequences and required receipt fields are independently asserted.
Allow up to four minutes on a shared runner. Normal success, failure and test timeout
clean up owned resources. Abrupt host termination can leave fixtures; inspect Docker
ownership labels before removing anything. This is single-node recovery evidence,
not broker HA or a human contributor usability study.

## Configure an ordinary deployment

Copy `zooglass.json`, `kafka.example.json` and `rabbitmq.example.json` into a private
working directory. The two adapter mappings deliberately select different fields:

| Input                       | Identity and sequence           | Required contribution |
| --------------------------- | ------------------------------- | --------------------- |
| Kafka `orders`, partition 0 | Entity key; offset plus one     | `orders.order`        |
| RabbitMQ payment envelope   | `entityId`; producer `revision` | `orders.payment`      |

Follow the [Kafka topic provisioning example](../kafka-orders/README.md#configure-your-own-local-example)
for the single `orders` topic. Replace its cluster ID and topic UUID with observed
values, use a fresh group, and retain the explicit start at zero. Follow
[RabbitMQ admission](../../adapters/rabbitmq/README.md#broker-admission-and-operator-commands)
for a dedicated durable quorum queue bound to a durable direct exchange with the
`payments` routing key. Fill in actual broker endpoints, cluster name, CA fingerprint,
least-privilege principal and explicit queue/target continuity statements. Queue
arguments must exactly match the configured limits and qualified policy.

Start the protected ZooGlass service using this directory's `zooglass.json`, a new
SQLite database and an operator listener on port 8081. If that port is occupied,
choose a free loopback port and change both adapter origins and the service
operator listener consistently; leave unrelated listeners running. Use the
[protected deployment guide](../../zooglass/docs/protected-deployment.md) for TLS,
policy and credentials. Both adapters run beside that loopback operator endpoint.
Use `-XX:-UseBASE64Intrinsics` for the qualified Kafka JVM profile. Set
`ZOOGLASS_OPERATOR_TOKEN`, `ZOOGLASS_RABBITMQ_PASSWORD` and
`ZOOGLASS_RABBITMQ_CA_FILE` through the environment; never commit secrets to JSON.

From the repository root, initialise two different journal directories:

```sh
export KAFKA_CONFIG=/absolute/path/kafka.json
export RABBIT_CONFIG=/absolute/path/rabbitmq.json
export KAFKA_JOURNAL=/absolute/path/kafka-journal
export RABBIT_JOURNAL=/absolute/path/rabbitmq-journal
export KAFKA_CP='adapters/kafka/target/classes:adapters/kafka/target/dependency/*'
export RABBIT_CP='adapters/rabbitmq/target/classes:adapters/rabbitmq/target/dependency/*'
java -XX:-UseBASE64Intrinsics --enable-native-access=ALL-UNNAMED -cp "$KAFKA_CP" \
  io.zooglass.kafka.KafkaInput init "$KAFKA_CONFIG" "$KAFKA_JOURNAL" 1
java --enable-native-access=ALL-UNNAMED -cp "$RABBIT_CP" \
  io.zooglass.rabbitmq.RabbitInput init "$RABBIT_CONFIG" "$RABBIT_JOURNAL" \
  QUEUE_CONTINUITY TARGET_CONTINUITY
```

Replace the final two arguments with the exact continuity strings in your RabbitMQ
configuration. They confirm an operator assessment, not an automatic history check.
On Windows, use `;` instead of `:` in Java classpaths.

## Publish and observe

`inputs.json` contains six staged inputs. For Kafka, publish `payload` as the JSON
value with `entity` as the Kafka key, using the ordinary console-producer command
in the Kafka example. For RabbitMQ, publish a persistent AMQP message whose body is
`{"entityId":"A","revision":1,"payload":{"status":"paid"}}` for entry 1.
Use the configured exchange/routing key, mandatory routing and publisher confirms;
omit priority and expiration. A publisher confirm is not a ZooGlass receipt.
Use your application's AMQP producer; the qualification helper is test infrastructure.

After each input, run the corresponding adapter for one delivery:

```sh
java -XX:-UseBASE64Intrinsics --enable-native-access=ALL-UNNAMED -cp "$KAFKA_CP" \
  io.zooglass.kafka.KafkaInput run "$KAFKA_CONFIG" "$KAFKA_JOURNAL" 1
java --enable-native-access=ALL-UNNAMED -cp "$RABBIT_CP" \
  io.zooglass.rabbitmq.RabbitInput run "$RABBIT_CONFIG" "$RABBIT_JOURNAL" \
  QUEUE_CONTINUITY TARGET_CONTINUITY 1
```

Read `/views/orders/A` and `/views/orders/B` from the protected HTTPS viewer endpoint
with its trusted CA and viewer token. The expected progression is:

| Entry | Input                           | Expected visible result                       |
| ----- | ------------------------------- | --------------------------------------------- |
| 0     | Kafka A placed                  | A partial; payment absent; order sequence 1   |
| 1     | RabbitMQ A paid, revision 1     | A ready; payment sequence 1                   |
| 2     | Kafka A packed                  | A packed and paid; order sequence 2           |
| 3     | RabbitMQ B paid, revision 1     | B partial; order absent                       |
| 4     | RabbitMQ A refunded, revision 2 | A packed and refunded                         |
| 5     | Kafka B placed                  | B ready; order sequence 3, payment sequence 1 |

Wait more than 15 seconds after a payment arrives: its freshness becomes `stale`,
but the data remains visible and the view can still be `ready`. A new payment
revision refreshes its contribution. Replaying the same committed publication does
not manufacture freshness. The final Kafka checkpoint is 3; RabbitMQ has no numeric
queue checkpoint corresponding to that position.

## Recover and reconcile

For ordinary restart, preserve each journal, broker history and the same target
SQLite store, then rerun the adapter. Pending publication recovery happens before
new intake. Held work needs investigation and explicit `retry`; an intake stop
needs reconciliation and `resume`. Use the adapter guides for those commands.

The scripted walkthrough proves receipt-loss boundaries reproducibly. Randomly
killing a manual run does not prove that it died between commit and receipt save.
An acknowledged RabbitMQ message is no longer available for replay from the queue.
Restoring only an older target database can therefore lose a contribution even
while a newer adapter journal records a successful receipt. Fence both adapters
before restoration and reconcile the complete recovery set; never treat matching
hostnames or a successful reconnect as proof of continuity.

This example qualifies same-store service restart, not arbitrary multi-source cold
restore, journal rewind, queue loss or cross-host failover. The focused RabbitMQ
acceptance tests separately demonstrate the target-only rollback limitation and
recovery using a preserved known-good target.

## Qualification record

An independent reviewer ran the published mixed recovery command on 5 December
2026 using prepared artifacts and both pinned local brokers. A separate ordinary
RabbitMQ walkthrough used copied configuration, the direct protected service,
`init/run/status/retry` commands and an independently written AMQP publisher with
persistent delivery, mandatory routing and confirms. It observed a partial paid
view, confirmed a newer payment while the target was offline, verified a durable
hold, restarted the same store and explicitly retried to obtain the refunded view.

Disposable broker TLS, credentials and policy infrastructure were supplied for that
walkthrough; production authentication deployment was not reassessed. Port 8081
was already occupied, so the reviewer used a free loopback port consistently. The
guide now makes that adjustment explicit. This is independent execution evidence,
not a human contributor usability study.

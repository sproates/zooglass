# RabbitMQ input adapter

The [client profile](../../docs/design/integrations/rabbitmq-client-qualification.md)
is accepted. The mapper and owned SQLite journal are delivered in PR #257.
PR #258 delivered the finite consumer, broker admission and recovery qualification. The profile is a sole-owner adapter using a
local journal and one dedicated quorum queue; broker HA is not qualified.

## Prepare and verify

Requires Java 25 and Python 3.9+. From the repository root:

    sh adapters/rabbitmq/prepare.sh
    python3 adapters/rabbitmq/run-tests.py

Preparation builds only the publication client, internal adapter storage and this
module in one reactor. It does not install snapshots or build ZooGlass. Verification
checks prepared identities and runs real SQLite and child-JVM contracts without
downloads, compilation, Docker or a service. Broker API checks remain separately
available in [qualification](qualification/README.md).

## Broker admission and operator commands

Start with [the configuration example](examples/input.json), replacing all placeholder
identities, continuity references and the CA fingerprint. The example source requires
a ZooGlass view `orders` with a `state` field receiving `orders` / `first` / `order`;
provision that view on the durable SQLite target before intake. The target operator
endpoint is loopback-only, so run the adapter alongside that protected endpoint.

Configure one broker host, explicit AMQP/management ports, the expected cluster
name, vhost, durable direct exchange, dedicated quorum queue and exact routing keys.
The source mapping, journal limits, queue bounds and queue/target continuity
statements are immutable journal identity. The protected ZooGlass endpoint requires `ZOOGLASS_OPERATOR_TOKEN`. Broker
credentials are supplied separately:
`ZOOGLASS_RABBITMQ_PASSWORD` and, for TLS, an absolute
`ZOOGLASS_RABBITMQ_CA_FILE` path. The configured CA SHA-256 is over its DER bytes.

TLS verifies CA trust and hostname on both AMQP and management HTTPS. The explicit
`loopback-plaintext` profile permits only 127.0.0.1. Redirects, unbounded management
responses and automatic connection/topology recovery are refused. The broker must
be the qualified RabbitMQ 4.4.1 profile on both interfaces. Cluster names are
cross-checked; matching names cannot prove that two endpoints share history.

Provision a `management`-tagged account with read permission for the queue and
no configure/write grants. The adapter verifies its management tag and uses only
read operations. An operator must verify the ACLs: the management tag alone does
not prove least privilege, and AMQP read permission also permits queue purge.
Both queue and target-store continuity remain trusted operator declarations.

Require explicit unlimited delivery attempts, reject-publish overflow, finite
queue message/byte limits and an acknowledgement timeout. Applied regular/operator
policies, extra arguments, missing/extra bindings or exchange policies are refused.
This intentionally supports a narrow provisioned profile instead of interpreting
arbitrary policy precedence. No command declares queues, creates bindings or purges.

With the prepared classpath `target/classes:target/dependency/*` under this directory:

    java --enable-native-access=ALL-UNNAMED -cp 'target/classes:target/dependency/*' \
      io.zooglass.rabbitmq.RabbitInput init CONFIG JOURNAL QUEUE_CONTINUITY TARGET_CONTINUITY
    java --enable-native-access=ALL-UNNAMED -cp 'target/classes:target/dependency/*' \
      io.zooglass.rabbitmq.RabbitInput status CONFIG JOURNAL
    java --enable-native-access=ALL-UNNAMED -cp 'target/classes:target/dependency/*' \
      io.zooglass.rabbitmq.RabbitInput run CONFIG JOURNAL QUEUE_CONTINUITY TARGET_CONTINUITY 100

Initialisation requires both configured continuity statements to be explicitly
confirmed, checks the broker and refuses an existing journal. Status works offline,
without credentials; it shows bounded counts, pending/held state and intake-stop
reason without revealing publication bodies or receipts. `run` and `retry` take the same continuity declarations followed by a maximum
of 1–1000 delivery episodes. `retry` releases held work explicitly; `resume` clears
an intake stop after operator reconciliation and does not release held work.
To retry held work, replace `run` with `retry` in the command above. To resume a
stopped journal, use `resume CONFIG JOURNAL QUEUE_CONTINUITY TARGET_CONTINUITY`
without an episode count, then run again. If both states exist, reconcile and
resume the stop before explicitly retrying the held publication.

The consumer resolves pending journal work before subscribing. A matching
resolved redelivery uses saved evidence without republishing. One raw channel owns
one subscription and a bounded delivery mailbox. Cancellation/shutdown invalidates
that authority; a late completion cannot use a replacement channel's reused tag.
A write already reserved when cancellation races it has an uncertain outcome on the
original channel. Stop reasons describe the first observed failure: `CANCELLED`
or `CHANNEL_SHUTDOWN` can also follow a reserved acknowledgement whose broker
outcome is uncertain. They are not assertions that no acknowledgement was sent.
Successful `basicAck` return is not a broker acknowledgement receipt.

The adapter also checks delivery age using its own monotonic clock, starting when
the Java callback begins. At the configured consumer timeout it refuses new
acknowledgement reservations with `LOCAL_DELIVERY_TIMEOUT` and retains the body
digest. The check runs when the owner next examines the session, including before
acknowledging and during close; it does not interrupt an ongoing publication or
promise a callback at an exact wall-clock instant. Broker cancellation can arrive
sooner. An acknowledgement already reserved can still race expiry or cancellation.
See the [qualified timeout limitation](../../docs/design/integrations/rabbitmq-client-qualification.md)
for the observed broker behaviour that requires this guard.

Runs are bounded to 60 seconds of intake (a current bounded operation may finish
later), five seconds of idle waiting and the configured episode count. Unexpected
metadata, policies or ownership stop intake. Messages must be persistent and omit
priority/expiration; actual exchange and routing key are checked before journal lookup.
Producer policy and administrative ownership remain trusted—already expired input
cannot be recovered by inspecting the messages that survive.

The separate real-service suite covers receipt loss, process death before intent
and after durable resolution, and recovery when an earlier acknowledgement
succeeded. It also verifies that memory-only or incomplete target evidence leaves
input held, and that a resolved duplicate cannot bypass metadata validation.

The live admission suite is `python3 adapters/rabbitmq/test/admission.py` from the
repository root after explicit preparation and availability of the pinned broker
image. It uses a temporary TLS broker and queue-scoped account, verifies certificate,
hostname, credential, ACL and unsafe-policy refusals, and removes its own container.
It never downloads an image or builds ZooGlass.

## Producer mapping

The body is strict UTF-8 JSON:

    {"entityId":"order-42","revision":7,"payload":{"status":"paid"}}

Source ID, epoch, type and required view fields are explicit mapping configuration.
Revisions are integer tokens from 1 through 9007199254740991. They may have gaps and
arrive out of order; the adapter does not invent a highest-revision checkpoint.
The original payload spelling is preserved, including exact large integers and
decimal values. Bodies are at most 32768 bytes; identifiers at most 128 UTF-8 bytes;
translated publications must fit the client's 65536-byte budget. Unknown fields,
duplicate keys, malformed UTF-8, invalid surrogate escapes and coercions are refused.

The original body SHA-256 identifies retained content. Delivery tags and broker
redelivery headers do not participate. Different bytes under a retained logical
identity stop intake even if they encode equivalent JSON.

## Durable evidence and recovery

The caller supplies an immutable configuration/continuity digest and finite row,
byte, receipt and lifetime-stream limits. Explicit create never overwrites a journal;
open never silently creates one. One unresolved publication exists globally.

- Admit saves the body digest, exact publication bytes and required targets before
  any send. Matching retained input returns the original translation and policy.
- Resolve requires a correlated durable receipt and accepted evidence for every
  required target. Memory-only, oversized, mismatched or incomplete receipts cannot
  authorise an acknowledgement.
- Hold persists a reason and optional receipt. Retry explicitly returns the original
  bytes to pending. A different delivery cannot bypass pending or held work.
- Identity conflicts and logical capacity refusals atomically persist an intake
  stop before reporting failure. A bounded reserved slot permits a stop at capacity.
  A stop can lack a body digest when the client rejected before a callback.
- Pending/retained lookup fails closed while stopped. Status remains readable.
  Resumption is an explicit operator action; it does not erase identity evidence.
- Full capacity still permits recovery of already admitted pending input and lookup
  of a matching resolved duplicate, unless a persisted stop needs explicit resumption.
- SQLite errors roll back admission. An uncertain commit or rollback poisons the
  connection; close and recover explicitly. A physical disk failure cannot promise
  that a new stop record was saved. Never acknowledge based on an exception.

No delivery tag or presumed broker-ack success is stored. The driver resolves saved
pending work before subscribing and acknowledges only the captured channel/tag.
Recovery does not wait for an already acknowledged message to reappear.
There is no automatic pruning, inferred replay floor or cross-host ownership.

Byte reservations bound logical retained evidence, not SQLite filesystem overhead.
Provision disk capacity independently. Restoring an older journal or target service
requires coordinated reconciliation; matching addresses/configuration are not proof
of continuous history. Journal files are trusted local application state.

## Source map and verification

| Source                                              | Responsibility                                                                                     |
| --------------------------------------------------- | -------------------------------------------------------------------------------------------------- |
| AdapterConfig.java                                  | Strict immutable configuration and journal identity; no embedded secrets.                          |
| BrokerSecurity.java                                 | TLS trust, hostname, credentials and bounded AMQP connection setup.                                |
| TopologyAdmission.java                              | Bounded scoped management reads and exact admitted queue/exchange/bindings.                        |
| RabbitInput.java                                    | Initialisation, offline status, finite runs, held retry and owned intake resumption.               |
| ConsumerRun.java                                    | Finite owner loop, pending-first recovery and durable stop handling.                               |
| DeliverySession.java                                | Captured-channel delivery tokens, bounded mailbox and callback invalidation.                       |
| PublicationRecovery.java                            | Durable receipt resolution, independent of broker acknowledgement authority.                       |
| InputMapping.java                                   | Strict envelope, raw payload preservation, original-body digest and required-target mapping.       |
| journal/Journal.java                                | Identity lookup, one pending intent, guarded receipt resolution, atomic intake stops and retry.    |
| journal/JournalSchema.java                          | RabbitMQ-specific SQLite tables and immutable configuration/limits.                                |
| ../storage/                                         | Shared owner locking, transactions and required-target encoding; no broker policy.                 |
| FoundationTest.java                                 | Mapping, restart, receipt policy, full-journal drain and child-process ownership/death.            |
| AdmissionContractTest.java                          | Configuration, bounded HTTP refusals and offline operator state.                                   |
| DeliverySessionTest.java                            | Captured channel/tag, callback cancellation, mailbox and acknowledgement races.                    |
| test/admission.py                                   | Real TLS/ACL/policy admission, initialisation and persisted startup stops.                         |
| BrokerSessionTest.java                              | Real cancellation, fresh/reused-queue timeout, body/header boundaries and bounded heap.            |
| test/session.py                                     | Pinned broker and unavailable-target orchestration for session/resource qualification.             |
| workbench/test/adapters/rabbitmq-recovery.test.ts   | Prepared real-service crash, held retry and required-receipt evidence.                             |
| workbench/test/adapters/rabbitmq-fixture-process.ts | Test fixture acquisition, cancellation and dependent cleanup.                                      |
| JournalFaultTest.java                               | Independent literal/hash vectors, concurrent conflicts, SQL-trigger rollback and real SQLITE_FULL. |

The shared storage extraction preserves Kafka's schema and checkpoint logic.
Compatibility was checked by opening pending and resolved journals created by the
pre-extraction Kafka classes. Delivery ownership has callback/race and exact local
deadline coverage; broker admission has real TLS/ACL/policy evidence. Broker tests
separately verify cancellation on a still-open channel, tag reuse, exact body/header
boundaries and recovery of unacknowledged input. The resource test places a 96MiB
confirmed backlog behind a 64MiB adapter heap and checks that prefetch retains only
one unacknowledged delivery. This is a bounded single-node qualification, not a
throughput benchmark or a broker HA guarantee.

## Qualification commands

After explicit adapter preparation and a separately prepared ZooGlass JAR:

    python3 adapters/rabbitmq/run-tests.py
    python3 adapters/rabbitmq/test/admission.py
    python3 adapters/rabbitmq/test/session.py
    cd workbench
    npm run test:rabbitmq

Prepare the pinned broker image before running any broker test. None of these test
commands pulls images, compiles Java or builds ZooGlass. The Workbench test accepts
`ZOOGLASS_PREPARED_SERVICE` as an optional directory containing `target/zooglass.jar`;
otherwise it uses the repository's prepared service. Test-only protocol relays block
observed receipt or management-response boundaries; production code has no crash hooks.

[Upstream security advisories](https://www.rabbitmq.com/security) and the
[Java client release](https://github.com/rabbitmq/rabbitmq-java-client/releases/tag/v5.38.0)
were rechecked on 5 December 2026. The selected broker 4.4.1 includes the published
November broker fixes. This is a dated dependency check, not an assurance against
future advisories or unqualified deployments.

## Example and acceptance

The [mixed-source order guide](../../examples/mixed-orders/README.md) combines
RabbitMQ payments with Kafka orders and shows independent recovery into one view.
Its [support matrix](../../examples/mixed-orders/support.md) separates integrated
proofs from component coverage and describes the target-only rollback limitation.

Run `npm run test:rabbitmq` from `workbench` after explicit preparation for both
the recovery suite and the producer-duplicate, retention and target-rollback cases.
The mixed walkthrough additionally needs prepared Kafka artifacts and its pinned broker.

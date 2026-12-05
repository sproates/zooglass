# RabbitMQ input foundation

The [client profile](../../docs/design/integrations/rabbitmq-client-qualification.md)
is accepted. The mapper and owned SQLite journal are delivered in PR #257.
This branch adds broker admission and a candidate consumer. The local ownership
checks pass; real-service crash, timeout and resource qualification remain required
before this branch is ready to merge.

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

Configure one broker host, explicit AMQP/management ports, the expected cluster
name, vhost, durable direct exchange, dedicated quorum queue and exact routing keys.
The source mapping, journal limits, queue bounds and queue/target continuity
statements are immutable journal identity. Credentials are supplied separately:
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

Initialisation requires both configured continuity statements to be explicitly
confirmed, checks the broker and refuses an existing journal. Status works offline,
without credentials; it shows bounded counts, pending/held state and intake-stop
reason without revealing publication bodies or receipts. `run` and `retry` take the same continuity declarations followed by a maximum
of 1–1000 delivery episodes. `retry` releases held work explicitly; `resume` clears
an intake stop after operator reconciliation and does not release held work.

The candidate consumer resolves pending journal work before subscribing. A matching
resolved redelivery uses saved evidence without republishing. One raw channel owns
one subscription and a bounded delivery mailbox. Cancellation/shutdown invalidates
that authority; a late completion cannot use a replacement channel's reused tag.
A write already reserved when cancellation races it has an uncertain outcome on the
original channel. Stop reasons describe the first observed failure: `CANCELLED`
or `CHANNEL_SHUTDOWN` can also follow a reserved acknowledgement whose broker
outcome is uncertain. They are not assertions that no acknowledgement was sent.
Successful `basicAck` return is not a broker acknowledgement receipt.

Runs are bounded to 60 seconds of intake (a current bounded operation may finish
later), five seconds of idle waiting and the configured episode count. Unexpected
metadata, policies or ownership stop intake. Messages must be persistent and omit
priority/expiration; actual exchange and routing key are checked before journal lookup.
Producer policy and administrative ownership remain trusted—already expired input
cannot be recovered by inspecting the messages that survive.

These delivery paths are not yet end-to-end qualified. Do not treat the admission
suite or mocked-channel race tests as proof of real ZooGlass crash recovery,
consumer timeout behaviour or the complete heap/header envelope.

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

No delivery tag or presumed broker-ack success is stored. The candidate driver
resolves saved pending work before subscribing and acknowledges only the captured
channel/tag. Real-service fault qualification must still demonstrate recovery when
an old acknowledgement succeeded and therefore produces no redelivery.
There is no automatic pruning, inferred replay floor or cross-host ownership.

Byte reservations bound logical retained evidence, not SQLite filesystem overhead.
Provision disk capacity independently. Restoring an older journal or target service
requires coordinated reconciliation; matching addresses/configuration are not proof
of continuous history. Journal files are trusted local application state.

## Source map and verification

| Source                     | Responsibility                                                                                     |
| -------------------------- | -------------------------------------------------------------------------------------------------- |
| AdapterConfig.java         | Strict immutable configuration and journal identity; no embedded secrets.                          |
| BrokerSecurity.java        | TLS trust, hostname, credentials and bounded AMQP connection setup.                                |
| TopologyAdmission.java     | Bounded scoped management reads and exact admitted queue/exchange/bindings.                        |
| RabbitInput.java           | Initialisation, offline status, finite runs, held retry and owned intake resumption.               |
| ConsumerRun.java           | Finite owner loop, pending-first recovery and durable stop handling.                               |
| DeliverySession.java       | Captured-channel delivery tokens, bounded mailbox and callback invalidation.                       |
| PublicationRecovery.java   | Durable receipt resolution, independent of broker acknowledgement authority.                       |
| InputMapping.java          | Strict envelope, raw payload preservation, original-body digest and required-target mapping.       |
| journal/Journal.java       | Identity lookup, one pending intent, guarded receipt resolution, atomic intake stops and retry.    |
| journal/JournalSchema.java | RabbitMQ-specific SQLite tables and immutable configuration/limits.                                |
| ../storage/                | Shared owner locking, transactions and required-target encoding; no broker policy.                 |
| FoundationTest.java        | Mapping, restart, receipt policy, full-journal drain and child-process ownership/death.            |
| AdmissionContractTest.java | Configuration, bounded HTTP refusals and offline operator state.                                   |
| DeliverySessionTest.java   | Captured channel/tag, callback cancellation, mailbox and acknowledgement races.                    |
| test/admission.py          | Real TLS/ACL/policy admission, initialisation and persisted startup stops.                         |
| JournalFaultTest.java      | Independent literal/hash vectors, concurrent conflicts, SQL-trigger rollback and real SQLITE_FULL. |

The shared storage extraction preserves Kafka's schema and checkpoint logic.
Compatibility was checked by opening pending and resolved journals created by the
pre-extraction Kafka classes. Candidate delivery ownership has focused callback/race
coverage, and broker admission has real TLS/ACL/policy evidence. Real ZooGlass crash
recovery, actual consumer timeout/cancellation and the complete resource envelope
remain the next qualification gate.

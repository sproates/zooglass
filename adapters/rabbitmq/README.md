# RabbitMQ input foundation

The [client profile](../../docs/design/integrations/rabbitmq-client-qualification.md)
is accepted. This branch adds the mapper and owned SQLite journal that the adapter
will use. It is not yet a runnable RabbitMQ consumer: broker acknowledgement,
security and real-service crash qualification remain subsequent work.

## Prepare and verify

Requires Java 25 and Python 3.9+. From the repository root:

    sh adapters/rabbitmq/prepare.sh
    python3 adapters/rabbitmq/run-tests.py

Preparation builds only the publication client, internal adapter storage and this
module in one reactor. It does not install snapshots or build ZooGlass. Verification
checks prepared identities and runs real SQLite and child-JVM contracts without
downloads, compilation, Docker or a service. Broker API checks remain separately
available in [qualification](qualification/README.md).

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

No delivery tag or presumed broker-ack success is stored. The future driver must
resolve saved pending work before subscribing, acknowledge only the current captured
channel/tag, and tolerate successful old acknowledgements without redelivery.
There is no automatic pruning, inferred replay floor or cross-host ownership.

Byte reservations bound logical retained evidence, not SQLite filesystem overhead.
Provision disk capacity independently. Restoring an older journal or target service
requires coordinated reconciliation; matching addresses/configuration are not proof
of continuous history. Journal files are trusted local application state.

## Source map and verification

| Source                     | Responsibility                                                                                     |
| -------------------------- | -------------------------------------------------------------------------------------------------- |
| InputMapping.java          | Strict envelope, raw payload preservation, original-body digest and required-target mapping.       |
| journal/Journal.java       | Identity lookup, one pending intent, guarded receipt resolution, atomic intake stops and retry.    |
| journal/JournalSchema.java | RabbitMQ-specific SQLite tables and immutable configuration/limits.                                |
| ../storage/                | Shared owner locking, transactions and required-target encoding; no broker policy.                 |
| FoundationTest.java        | Mapping, restart, receipt policy, full-journal drain and child-process ownership/death.            |
| JournalFaultTest.java      | Independent literal/hash vectors, concurrent conflicts, SQL-trigger rollback and real SQLITE_FULL. |

The shared storage extraction preserves Kafka's schema and checkpoint logic.
Compatibility was checked by opening pending and resolved journals created by the
pre-extraction Kafka classes. The scope here ends at local durable resolution:
real ZooGlass receipts, RabbitMQ channel ownership and end-to-end recovery require
the next implementation gate.

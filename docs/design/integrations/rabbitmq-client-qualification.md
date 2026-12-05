# RabbitMQ client selection and first input contract

Accepted in PR #256 under the [upstream programme](kafka-and-rabbitmq-adapters.md).
This is a finite client and broker qualification, not an implemented adapter or
end-to-end ZooGlass delivery guarantee.

## Selected client and broker

Use the official AMQP 0-9-1 Java client 5.38.0, RabbitMQ 4.4.1 and Java 25.
Both releases were checked against upstream release metadata on 4 December 2026.
The [standalone probe](../../../adapters/rabbitmq/qualification/README.md) pins
the broker image digest and dependency SHA-256 hashes. No ZooGlass build is needed.
Recheck advisories before accepting the deployable adapter; this pair does not
imply support for every broker version.

Java provides explicit recovery switches, raw channel ownership, bounded RPCs,
publisher confirms and an inbound body-size limiter. It also reuses the existing
Java publication client. Node amqplib was considered: its body assembler collects
the declared message before calling application code, without an equivalent
per-connection application body budget. Broker limits would still be necessary.
This choice costs a JVM process but avoids introducing a second receipt boundary.
AMQP 1.0 and RabbitMQ Streams clients are different protocols and outside this
queue profile.

References: [Java releases](https://github.com/rabbitmq/rabbitmq-java-client/releases/tag/v5.38.0),
[broker release](https://github.com/rabbitmq/rabbitmq-server/releases/tag/v4.4.1),
[Java API guide](https://www.rabbitmq.com/client-libraries/java-api-guide),
[amqplib assembler](https://github.com/amqp-node/amqplib/blob/v2.4.3/lib/channel.js).

## Producer contract

The proposed first body is strict UTF-8 JSON with exactly three fields:

    {"entityId":"order-42","revision":7,"payload":{"status":"paid"}}

Source ID, epoch and event type are fixed in the queue's adapter configuration.
The adapter maps entityId to sourceEntityId, revision to publicationSequence and
preserves the payload object. No executable transforms or inferred progress.
Require an exact integer revision from 1 through 9007199254740991, increasing per
entity across all admitted event types; gaps are valid. Floating/coerced values,
duplicate JSON keys, missing identity, invalid UTF-8 and unsupported fields fail
closed. Define decoded identifier/payload limits during implementation.

Retries retain the same logical identity and source bytes. Journal a digest of
the original body and exact translated publication bytes. Broker-added redelivery
flags, delivery tags, x-delivery-count and x-acquired-count are not logical identity
or immutable application content. message_id is optional diagnostic metadata,
not a replacement for the required entity revision. Conflicting bytes for a
retained identity stop the adapter, even when they describe equivalent JSON.
Producer retry must not refresh receipt-age freshness.

An older revision inside ZooGlass's retained identity range may be durably accepted
without replacing the latest value. An unseen revision below that range remains
unresolved and unacknowledged. Producer confirmation is not a ZooGlass receipt.

Publish persistent messages with mandatory=true. Correlate returns and require
positive publisher confirms; neither a socket write nor a confirm without checking
returns establishes routing. On nack, returned input or an ambiguous confirm,
retain the original identity and bytes for explicit recovery. Multiple bindings
can yield partial delivery: one queue can accept while another rejects. Retrying
must tolerate duplicates and cannot allocate a fresh revision to hide uncertainty.

## Provisioning and retention

Use one dedicated durable quorum queue and a direct durable exchange, with explicit
bindings and no competing application workers on that queue. Existing applications
use their own queue. Coverage begins after the adapter binding is established.
Mandatory publication plus a publisher confirm proves neither that this particular
queue received the event nor that ZooGlass accepted it: another bound queue can
satisfy routing.

The first profile requires:

- Explicit x-delivery-limit=-1 at declaration. Default quorum delivery limits can
  discard poison input. On 4.3+, basic.nack with requeue does not increment the
  failure counter; the probe uses basic.reject, not that misleading control.
- Explicit reject-publish overflow and finite queue byte/count limits. Reject
  overflow can overshoot its nominal length while messages are in flight; it is
  backpressure, not an exact process-memory ceiling.
- No queue/message TTL, queue expiry, dead-letter routing or priority-driven
  reordering in the admitted producer contract. Publishers must omit expiration.
- Read effective regular/operator policies and bindings at admission; refuse
  unsupported changes. Broker administration and producer policy remain trusted.
  Names alone cannot detect a purge or a restored/recreated queue.
- Operator-established continuity of broker/vhost, queue/binding history and the
  target SQLite store. Stop for reconciliation after uncertain continuity.
- Finite consumer acknowledgement timeout, recorded in configuration. A timeout
  or consumer cancellation invalidates the delivery episode; it is not permission
  to acknowledge or skip work.

The client must bound headers/frames, raw body, decoded JSON and translated output,
not just set prefetch. Initial proposed body maximum is 32768 bytes. Java 5.38.0
rejects a declared body size greater than or equal to its inbound setting, so set
32769 for an inclusive 32768 limit. Negotiate an 8192-byte frame maximum and check
header refusal at this boundary. Application headers are omitted from translated
publications. Provision a compatible broker message limit.

See [quorum policies](https://www.rabbitmq.com/docs/quorum-queues),
[overflow](https://www.rabbitmq.com/docs/maxlength),
[TTL](https://www.rabbitmq.com/docs/ttl) and
[client body check](https://github.com/rabbitmq/rabbitmq-java-client/blob/v5.38.0/src/main/java/com/rabbitmq/client/impl/CommandAssembler.java).

## Ownership and acknowledgement

Disable automatic connection and topology recovery. One local journal lock and
one owner-controlled credential/host own intake; prefetch is one. Quorum queues
ignore exclusive consumption and single-active-consumer admits standby takeover:
neither is a substitute for adapter ownership. A sole credential connection limit
can strengthen deployment enforcement; it does not fence a copied journal on its
own. Verify least-privilege credentials and TLS during implementation.

Capture the raw Channel and delivery tag together. Never acknowledge a stale
completion on a replacement channel: both channels may have tag 1. Acknowledge
only that delivery, with multiple=false, after saving a correlated durable
committed/sqlite or duplicate/alreadyCommitted outcome and all required targets.

The configured consumer timeout also bounds acknowledgement authority locally.
The adapter samples a monotonic clock at entry to the delivery callback, before
the callback waits for the session monitor. Time spent queued or publishing
counts towards the same delivery budget. At the first owner check at or after
expiry, the session stops with `LOCAL_DELIVERY_TIMEOUT` and retains the body
digest. The check runs immediately before reserving an acknowledgement on the
captured channel. An earlier reservation can race expiry or broker cancellation.
Network transit and client dispatch precede the local measurement. A blocked
publication observes expiry when the owner next checks or closes the session.

On restart resolve saved pending publications before registering the consumer.
Saved resolved evidence permits a matching redelivery to be acknowledged without
republishing. If the old ack succeeded, processing the next message is valid;
recovery must not wait for an already-removed message. An RPC following ack is used
only as a test fence, not advertised as a production consumer-ack receipt.

Held outcomes stop intake and require explicit action; no automatic requeue loop,
dead-letter success or fresh sequence. The journal is finite and not automatically
pruned. Queue acknowledgements do not establish a safe arbitrary identity-retention
floor. RabbitMQ read permission also permits purge, so ACLs alone do not prove
queue continuity.

## Qualification boundary

The probe independently observes routing, prefetch, raw-channel tag reuse,
redelivery, successful acknowledgement without redelivery, default delivery-limit
loss, rejection rather than overflow loss, body-size refusal without ack, and
queue-deletion cancellation without automatic subscription recreation.
Its 64 MiB Java heap is a finite probe setting, not adapter memory qualification.

The [runnable adapter](../../../adapters/rabbitmq/README.md) adds the strict mapper,
owned journal, pending-first recovery and acknowledgement checks. Its separate
suites exercise the raw channel, the pinned broker and real ZooGlass receipts.
Final acceptance also requires the RabbitMQ and mixed-source guides.
Single-node broker evidence does not qualify broker HA.

## Local evidence, 4 December 2026

The final pinned fixture and prepared client passed all six API groups on macOS
arm64 with Java 25.0.5.0.2. The test uses a single Linux broker in Docker; it is not
a multi-node or cross-platform support claim. The same six groups passed on hosted Linux in CI47433571864.

| Group          | Independent observation                                                                                                                                                                     |
| -------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Routing        | Pre-binding input absent from adapter queue; existing application queue retains both inputs; unroutable publication returns NO_ROUTE despite confirmation.                                  |
| Ownership      | First callback retains exact body and ID; second message stays ready under prefetch one; old raw channel refuses its tag; fresh channel reuses tag 1; acknowledged input does not reappear. |
| Delivery limit | Explicit unlimited policy retains identity through 24 counted failures; default policy removes input after 21 failures, before a confirmed marker.                                          |
| Overflow       | Queue accepts at least two inputs, then nacks; every confirmed ID and body drains in order without extra input.                                                                             |
| Body bound     | Exactly 32768 bytes reaches the callback; 32769 closes the client with the precise size-limit cause before callback and remains unacknowledged for a larger observer.                       |
| Cancellation   | Deleting a queue with outstanding input triggers the registered cancellation; channel remains usable, passive declaration returns 404, and recreation inherits no consumer.                 |

A separately prepared temporary mutant removed the first consumer's prefetch
limit. It failed at the expected second-delivery assertion. Changed class bytes,
an extra prepared file and a symlinked prepared directory each failed validation
before broker startup. The normal probe includes loss and oversize negative
controls; failure of those controls prevents its pass record.

The API probe preserves bytes containing a large revision. Separate foundation
tests in this branch verify strict revision validation and durable conflict stops.
They do not substitute for real-service recovery or broker acknowledgement proof.

## Adapter timeout observations, 5 December 2026

A fresh quorum queue declared with a 60,000 ms consumer timeout cancelled an
unacknowledged delivery at about 60 seconds while leaving its channel open.
The observer recovered the original body with the redelivery flag.

The same pinned broker sometimes missed the notification on a reused queue.
Read-only inspection found a 60,000 ms timeout on both the queue and the active
consumer. After an earlier queue timer fired, the quorum state recorded the
outstanding delivery's deadline, but its timer list contained no consumer
timeout timer. The delivery remained checked out past that deadline and the
client received no cancellation within the 145-second observation window.
Other runs on a reused queue delivered the cancellation at about 60 seconds.

With the local guard enabled, the fresh-queue test independently observed the
incoming AMQP `basic.cancel` frame. The reused-queue test observed
`LOCAL_DELIVERY_TIMEOUT` at 60,014 ms. Both sessions refused a late acknowledgement
and an independent consumer recovered each original body. The guard uses no
background timer.

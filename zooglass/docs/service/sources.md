# Connect event sources

A source turns a change in another system into a ZooGlass publication. ZooGlass
owns the resulting views; the source owns obtaining the change, assigning its
identity and keeping enough information to retry it safely.

For example, an order service knows that order `order-42` was placed. A payment
service knows that payment `payment-9` succeeded. Their publications can contribute
to the same order view even though their identifiers and delivery schedules differ.
The [first-view walkthrough](getting-started.md) demonstrates this mapping.

## Choose the connection

| Source system | Starting point | What the integration owns |
| --- | --- | --- |
| Application code | Publication WebSocket or the repository-local Node client | Durable intent, stable sequence allocation and receipt policy. |
| Kafka | Kafka input adapter | A fixed partition inventory, local journal, mapping and checkpoint decisions. |
| RabbitMQ | RabbitMQ input adapter | A dedicated quorum queue, local journal, producer identities and acknowledgement decisions. |
| Polling, webhooks or another transport | Application-owned producer | How observations become identified publications, and what constitutes recoverable input. |

The broker adapters run as separate processes. They are not enabled by adding a
broker URL to the service configuration. Use the adapter's own configuration and
provisioning guide. Broker retention, local journal continuity and ZooGlass storage
all participate in recovery; losing one cannot be repaired by retries alone.

## Define the source contract

Declare the source and its epoch in the runtime configuration, then reference its
source ID and event type from a view field. A stream is the tuple of `sourceId`,
`epoch` and `sourceEntityId`. Its publication sequence is shared across event types
and must be an integer from 1 to 9007199254740991.

Allocate a new sequence for a new publication, and preserve the original sequence
when retrying. Persist the allocation with the outgoing intent when failure could
otherwise reuse a sequence for different content. An epoch identifies a sequence
namespace; it is not a value to regenerate on every connection. Changing a source's
epoch can also be incompatible with an existing persistent store.

For the Orders configuration, send this JSON text to the `/events` WebSocket:

```json
{
  "sourceId": "orders",
  "epoch": "run",
  "sourceEntityId": "order-42",
  "publicationSequence": 1,
  "type": "updated",
  "payload": {"state": "placed"}
}
```

The payload is an object. The envelope carries identity and ordering; a timestamp
or sequence inside the payload does not replace `publicationSequence`. Keep the
original envelope and payload until its outcome has been resolved. The
[wire reference](../publications.md) covers validation, limits and exact outcomes.

## Decide when input is complete

An accepted identity does not mean every intended field changed. Inspect both the
top-level receipt and the target/field outcomes required by your integration.
For instance, an unknown payment mapping may be rejected for one view even though
another view accepts it. A delayed value can be accepted without changing the
selected value. Required contributions can keep a view waiting after publication.

| Receipt | Producer action |
| --- | --- |
| `applied` / `memory` | Accepted in memory. Do not treat this as durable storage. |
| `committed` | Persistently accepted; also check the required target and field evidence. |
| `duplicate` / `alreadyApplied` | Retained memory acceptance. It does not become durable because it was retried. |
| `duplicate` / `alreadyCommitted` | Retained durable acceptance; inspect the saved target evidence. |
| `rejected` | Inspect the reason. Correct the integration or resolve capacity/retention policy; do not loop blindly. |
| `failed` or no usable receipt | Outcome remains unresolved. Retry the original publication after recovery. |

A duplicate returns the original outcomes, not a new evaluation against the current
view definitions. Registering a view and replaying old identities will not backfill
it. Historical migrated receipts may lack target evidence; treat missing evidence
as unknown rather than claiming your required field was accepted.

For durable upstream acknowledgement, first persist the matching durable receipt
and required-target decision locally, then advance the upstream checkpoint. Your
application transaction and ZooGlass's transaction are separate. The
[durable order outbox](../../../examples/order-outbox/README.md) demonstrates saving
business work and publication intent together, then resolving delivery separately.
The [Node publication client](../../../clients/node/README.md) helps with bounded
transport retries and receipt assessment; it has no durable queue and is not an npm
release or a browser client.

## Recover a lost receipt

Suppose ZooGlass commits an update but the connection closes before its receipt
arrives. Reconnect and resend the same identity and content. While the identity is
retained, ZooGlass returns its original outcome without applying it again.
Reusing the identity for changed content is a conflict. Allocating a new identity
for the same unresolved work can apply it twice.

Duplicate retention is bounded by the configured identity window. If a retry falls
outside retention, reconcile against your own durable input and recovery policy;
ZooGlass cannot reconstruct an evicted receipt. After a memory restart, neither
old views nor duplicate identities remain. Durable broker checkpoints therefore
need persistent ZooGlass storage and the adapter's required-target checks.

## Kafka

The [Kafka walkthrough](../../../examples/kafka-orders/README.md) supplies runtime
and adapter configurations for orders, payments and couriers. The adapter consumes
a fixed topic/partition inventory and binds its journal to the declared broker,
source and target-store identities. Kafka offset plus one supplies the publication
sequence in this profile; input mapping supplies the entity and payload.

The adapter journals the mapped publication, sends its original bytes and saves
qualified durable receipt evidence before advancing the Kafka checkpoint. Required
field refusal holds the input for explicit operator action. Changing a topic's
identity, resetting positions or restoring a target database independently of the
journal requires reconciliation, not simply restarting the process.

Read the [Kafka adapter guide](../../../adapters/kafka/README.md) for supported
broker security settings, permissions, finite-run commands and recovery. Its
qualified broker profile does not establish arbitrary multi-broker failover.

## RabbitMQ

The [mixed-source example](../../../examples/mixed-orders/README.md) combines Kafka
orders and RabbitMQ payments into one view. The RabbitMQ adapter uses a dedicated
quorum queue and an owned SQLite journal. Publications derive their identities
from the producer envelope, not from delivery tags: tags belong to a channel and
can change on redelivery.

Pending journal work is resolved before new intake. A matching resolved redelivery
uses saved evidence without republishing. A return from `basicAck` is not an
acknowledgement receipt from the broker, so redelivery still needs a stable producer
identity and the journal. Queue or target-store restoration requires an explicit
continuity decision.

The [RabbitMQ adapter guide](../../../adapters/rabbitmq/README.md) defines the exact
provisioning, producer envelope, limits, credentials and run/retry/resume commands.
The adapter verifies a deliberately bounded queue profile and does not create
queues or interpret arbitrary broker policies. Broker HA remains outside its
qualified profile.

## Separate producers from viewers

The local walkthrough uses open access on loopback. In protected deployment,
trusted producers connect to the separate loopback operator listener with its bearer
token. Browser viewers use the HTTPS/WSS listener and application policy decisions.
Never place the operator token in browser JavaScript. Remote producers need an
application-owned local ingress arrangement; publishing the operator listener
through a proxy is not the supported deployment.

See [protected deployment](../protected-deployment.md) for exact listener, TLS and
authorisation settings. Progress watermarks and retained-fact retirement use their
own control interfaces; they are explicit source promises, not automatic consequences
of receiving a data publication. Their contracts are in [source progress](../source-progress.md)
and [fact collections](../fact-collections.md).

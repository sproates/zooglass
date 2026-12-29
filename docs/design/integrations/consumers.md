# Integrating consumers of ZooGlass views

Design proposal based on main `299348c`. This completes the consumer-side guide
foundation for UIs, application services and downstream processors. Existing
snapshot/subscription behaviour is implemented; the new packaged helpers and combined
examples proposed here are not. No durable output connector is implied.

ZooGlass delivers current materialised state. A consumer must decide whether that
state is usable for its purpose, how to recover after interruption and whether
missing intermediate transitions matters. Those decisions differ by consumer role.

| Role | Suitable existing contract | Boundary |
| --- | --- | --- |
| UI | Current snapshot followed by full replacement snapshots | Reconnect replaces local state; intermediate transitions may be missed. |
| Application service | Authorised point-in-time HTTP read or maintained current-state subscription | No transaction with the caller's business operation or atomic multi-entity read. |
| Downstream processor | Reconcile a destination towards observed current state | Not an acknowledged, replayable stream of every change or exactly-once side effect. |

## Common contract and existing clients

[Service interfaces](../../../zooglass/README.md#live-subscriptions) expose HTTP
snapshots and `/views/live`. The [delivery contract](../client-delivery.md) defines
baseline admission, versions, queue policies and reconnect. A known view with no
retained data is a normal snapshot, not an unknown resource. An authorised HTTP
lookup can report a checked unknown view as 404; a live subscription reports a
resource error, not an HTTP status.
Empty data can occur at a positive version or while required contributions are missing.

A successful subscription acknowledges `freshSnapshot`, then sends its complete
baseline. Each later update is another full snapshot, including provenance and
status. Apply a replacement, not a patch: an absent old field must not survive
because the consumer merged objects. A reconnect starts a new generation; accept
its baseline even when its version is equal, lower or zero. Version gaps do not
prove lost events because revisions can advance for other entities. After the
baseline, require strictly increasing versions for that same active resource and
generation, including status-only updates. A duplicate/regressing version, wrong
resource or update before the baseline is a protocol failure requiring recovery.
The lower/equal/zero exception applies only to a new generation's baseline.

There is no subscription replay cursor. FIFO protects queued order while connected,
not durability over a disconnect. Coalescing intentionally skips waiting intermediate
states. Queue limits can close the connection; an oversized baseline requires a
smaller view or appropriate configured budget, not an endless retry loop.

Existing reference material includes the [protected browser acceptance](../../../workbench/docs/protected-client-acceptance.md)
and [HA Node client](../../../workbench/docs/ha-client.md). The latter already exposes
baseline recovery, obsolete-response suppression, explicit clear/refusal events and
bounded recovery for its qualified HA profile. It is not a browser SDK or a general
cross-origin claim. Extend or package verified behaviour where it fits, rather than
writing another independent reconnect implementation. Keep standalone and HA deployment
contracts distinct, including HA incarnation changes that require reconciliation.

## UI: display state, uncertainty and access explicitly

Consider an order screen showing order, payment and courier contributions. The UI
owns rendering and presentation rules; ZooGlass owns the configured reconciled state.
The UI should not reconstruct event history or duplicate source-selection strategies.

1. Select an authorised view/entity and start a locally identified connection and
   subscription generation. Serialise subscribe/unsubscribe commands; don't overlap
   repeated commands for one resource without a proven correlation protocol.
2. On `subscribed`, wait for that generation's baseline. Do not treat the acknowledgement
   as data readiness. Apply the full baseline before displaying it as current.
3. Replace full state on each accepted update. Render missing contributions, freshness
   and source provenance according to the product. “Waiting”, “stale”, “unavailable”
   and a known empty result must not all appear as a zero or successful empty list.
4. On interruption, retire the generation and reject its late callbacks. Recover with
   bounded backoff, resubscribe, then replace with the new baseline. An old HTTP read
   or error must not overwrite a newer socket presentation.

For the first protected example, clear displayed and hidden sensitive state whenever
connection/access ownership is uncertain, denied or revoked. Include charts, markers,
selection caches and derived values. A refusal is not permission to keep an old
sensitive snapshot visible. Reauthorise on recovery. Applications choosing a
last-known offline display need a separately approved access/storage policy; do
not weaken the protected example implicitly. See [protected deployment](../../../zooglass/docs/protected-deployment.md).

If HTTP is used for an initial placeholder, treat it as independent of the socket
subscription. Its later-arriving result cannot replace a subscription baseline.
Baseline admission itself avoids the read/subscribe race within the live protocol;
there is no need to manufacture a replay cursor from the HTTP version.

Keep decoding, rendering and local queues bounded. Slow renderers may keep only the
newest pending full state where the UI contract permits, without implying every
transition was shown. Don't launch business side effects from rendering a baseline.
On close code 1009 diagnose view/budget size; on overflow or ordinary connection loss
use bounded recovery. Report exhausted recovery as unavailable with an explicit retry.

## Services: a read is evidence, not a business transaction

A service can read an order view to assemble a response. It must inspect the configured
view's status, contribution provenance and freshness policy alongside `data`.
Required field presence does not prove that all services responded to this request,
that their values came from one transaction, or that the business operation is safe.
Receipt age measures contribution receipt, not source event age.

For a bounded first example, read one view/entity through the authorised viewer
interface with a deadline and response byte limit. Preserve exact identifiers and
protocol numbers. Return one of current usable snapshot, known-but-not-ready result,
refusal or unavailable under the application's explicit policy. Classify stale or
age-unknown data according to that policy, rather than treating HTTP 200 as approval.
Don't translate a timeout/access failure into an empty business result.

An HTTP read is a point-in-time observation. If the caller acts later, state may have
changed. ZooGlass supplies no transaction that combines the read with a remote charge,
stock reservation or workflow update. Such decisions require the authoritative
system's validation/idempotency/concurrency mechanism. Reading several entities or
views does not create a common snapshot boundary; matching version numbers are not
a cross-service consistency proof.

A maintained service cache can use the UI generation/replacement rules, with an
explicit freshness/access policy. On restart, reauthorise and obtain a fresh baseline
before treating it as current. Bound resource count, bytes and retention, and scope
cache entries by tenant, principal/access context, view and entity. Never share a
cached authorised response between callers without an equivalent access decision.
A standalone completed read remains a historical observation; label its age if kept.

The caller must own correlation for request-scoped fan-out. Publishing a request ID
into payloads does not make existing values belong to that request. The
[API integration proposal](https://github.com/sproates/zooglass/blob/61d7298/docs/design/integrations/apis.md)
sets out that boundary. No request coordinator is proposed as an implicit feature of
a viewer library.

## Downstream processors: reconciliation versus every transition

A search index or display cache may only need to match the latest state. A billing
ledger, audit trail or notification workflow may require every transition. The
subscription contract suits the former only under an explicit recovery design.

For a fixed bounded set of resources, a proposed reconciler subscribes to authorised
baselines and derives destination replacements from them. Store a durable desired
state and a locally assigned operation identity before writing the destination.
Allocate a distinct durable per-resource write ID and monotonic destination fence
for every replacement, including multiple updates in one subscription generation.
Bind the ID/fence and exact desired content atomically. Include deployment identity,
resource identity and reconciliation generation;
ZooGlass version alone is not a permanent idempotency key across restart or rebuild.
Use a destination operation whose retry semantics are established, such as a
version-fenced idempotent replacement. Do not assume any arbitrary external API is
safe to repeat.

Bound each resource to one immutable in-flight operation and one latest pending
desired replacement. Coalescing pending desired state is allowed only under this
latest-state contract. Persist the terminal outcome before advancing. Resolve an
ambiguous operation under its original identity before a later operation can
overtake it. If a newer desired snapshot arrives, persist it as subsequent desired
state; don't let a late older write overwrite it. A timeout or connection reset
alone does not prove the old write stopped. Without destination fencing, idempotent
result lookup or another proven way to settle that ambiguity, stop rather than
claiming safe automated convergence. A lookup returning “not found” is insufficient
if a delayed original request can still apply afterwards. On process replacement prevent overlapping
workers and retain unresolved operations.

After subscription interruption, obtain a fresh baseline and reconcile towards it.
This can repair current state but cannot reconstruct all intermediate transitions.
A sequence A→B→A while disconnected can look unchanged. No amount of consumer-side
journalling can recover a transition it never received. FIFO and local side-effect
idempotency do not turn this into durable event delivery.

The first example must have an explicit resource inventory. The snapshot API does
not imply a feed that enumerates every entity or tells the processor what disappeared.
An empty known-resource baseline needs a defined destination interpretation; a
refusal/unavailable read is not deletion evidence. A source's explicit `present:false`
wrapper is meaningful only under that integration's contract. Losing access must
stop new writes and protected retries until authorisation is restored, and trigger
the destination's agreed retention/removal policy, not
silently retain protected data forever or invent a source deletion. Already issued
external effects cannot be revoked by closing a ZooGlass subscription. If access
loss requires a purge, settle the in-flight write or use a higher destination fence
that prevents it restoring purged data. A best-effort delete followed by an older
write completing is not a safe purge. Persist this recovery obligation across restart.

Every-transition output needs a durable log or outbox, consumer
positions, acknowledgement/replay and retention contracts, plus side-effect recovery.
The [Kafka and RabbitMQ upstream adapter proposal](kafka-and-rabbitmq-adapters.md) does not include this
capability. The [downstream output design](downstream-output.md)
has an [unreleased embedded reader](../../../zooglass/embedded/durable-output.md)
for one consumer and one fixed SQLite view. The
[fulfilment example](../../../examples/embedded-fulfilment/README.md) shows
how to apply a change to a separate database before acknowledging it.
Current releases have no durable change reader.
Audit requirements may instead belong
at the source's authoritative event log. Don't promote a live-view callback into a
reliable notification or billing feed by example code.

## Support to compare

The [browser viewer design](browser-viewer.md) describes how the [experimental module](../../../clients/browser/README.md) handles fixed groups of standalone WebSocket subscriptions.
A viewer library could expose a clear lifecycle: waiting for baseline, current,
cleared/refused and unavailable, with bounded recovery and generation ownership.
Reuse the existing reference clients' qualified behaviour; choose language/deployment
scope explicitly. A service read helper could preserve protocol values and classify
transport/access/readiness outcomes without making business decisions.

A downstream reconciliation example would be useful only with a named destination
and demonstrated idempotency/fencing contract. It is larger than a callback wrapper.
A network connector would still need its own access and recovery contract.

Prioritise support based on repeated integration work and maintenance burden across
the seven input categories and these roles. UI rendering, business approval, source
completeness and external side-effect semantics stay with their respective owners.

## Evidence before claiming new guides verified

Use prepared ZooGlass artifacts and real HTTP/WebSocket interfaces. Check full state,
status and user-visible clearing with independent expectations. UI cases cover a
commit racing subscription, equal/lower/empty reconnect baseline, obsolete callbacks
and HTTP responses, invalid same-generation versions/resource/baseline order,
revocation, queue overflow, oversized baseline and recovery expiry.
Service cases cover known empty versus 404, not-ready/stale/age-unknown outcomes,
wrong access context, timeouts and cache invalidation on recovery.

For a reconciler, use a controlled real destination interface to test crashes before
and after side effects, lost responses, old writes completing late, restart ownership,
two updates within one subscription generation, reconnect after unseen transitions,
absent inventory, loss of access and a delayed write racing required purge. Demonstrate
that latest-state convergence does not prove every-transition delivery. Existing
runtime/client tests establish their documented contracts; these new combined guide
examples and any packaged libraries remain future work.

# Integrating application-owned producers

Accepted category design, originally based on ZooGlass main `299348c`. The
[Node publication client](../../../clients/node/README.md) is delivered. Its bounded
[durable order outbox example](../../../examples/order-outbox/README.md) is implemented
and under review, with transaction, process-crash and protected-service evidence.
Broader integrations described here still require their own qualification.

An order service already knows when an order changes. It can publish that change
to ZooGlass, which maintains an order-status view for a UI. The application owns
the business transaction and publication delivery; ZooGlass owns configured view
updates, retained duplicate detection and view delivery. The dispatcher sends on
WebSocket `/events`; a viewer reads `GET /views/order-status/order-42` or subscribes
through the documented viewer interface.

The useful guarantee is precise: a committed business change leaves a durable
publication intent, and retrying that same publication within ZooGlass's retained
identity window does not apply it twice. This is not a transaction spanning the
application database and ZooGlass, nor a guarantee that every UI sees every change.

## Deployment and existing building blocks

The baseline uses one ZooGlass instance with SQLite on a local filesystem, one
application database and one dispatcher. The application database must support an
atomic transaction covering business data, sequence allocation and the outbox row.
An outbox is a durable table of publications waiting for delivery. The database
technology and client language are deliberately unselected.

```mermaid
flowchart LR
    A[Order service] -->|One transaction| B[Business data and publication outbox]
    B -->|Read pending publication| C[Local dispatcher]
    C -->|Publication and receipt| Z[ZooGlass with SQLite]
    Z -->|Authorised snapshot and live view| U[Application UI]
    C -->|Record resolved outcome| B
```

Use the existing contracts rather than creating another ingestion protocol:

- [Publication envelopes, receipts and retention](../../../zooglass/docs/publications.md).
- [SQLite restart and storage failures](../../../zooglass/docs/sqlite-storage.md).
- [Source progress and receipt-age freshness](../../../zooglass/docs/source-progress.md).
- [Protected deployment](../../../zooglass/docs/protected-deployment.md).
- Workbench's [publication helper](../../../workbench/src/execution/publication-receipt.ts)
  demonstrates sending and checking receipt identity. It is test infrastructure,
  not a durable producer SDK, and top-level acceptance alone is insufficient here.
- The [HA reference producer](../../../workbench/src/service/ha/producer.ts)
  retains bytes and handles bounded recovery with runtime-incarnation checks.
  Reuse its lessons when designing a client; its HA contract is not the standalone
  SQLite recipe below and it does not supply a business-database outbox.

In protected mode the dispatcher connects to the loopback operator listener with
its operator token. Do not expose that listener through a proxy or port mapping.
A remote application needs an application-owned local producer, for example one
that reads its durable outbox over an authenticated database connection. Database
credentials, network policy and deployment of that producer remain application
responsibilities. Browser clients use the separate viewer interface.

## One concrete publication

Configure source `orders`, epoch `orders-v1`, and view `order-status` with field
`order` consuming type `order.updated` using `latestBySequence`. Preserve the order
ID with the default entity resolver. Use untracked source progress for this first
recipe. A sequence allocation discipline alone need not imply a completeness promise.

For order `order-42`, a business transaction allocates sequence 17 and stores:

```json
{
  "sourceId": "orders",
  "epoch": "orders-v1",
  "sourceEntityId": "order-42",
  "publicationSequence": 17,
  "type": "order.updated",
  "payload": { "status": "dispatched" }
}
```

The sequence counter belongs to `(sourceId, epoch, sourceEntityId)` and spans all
event types in that stream. Allocate it atomically with the business change and
outbox row, serialising concurrent changes for that entity. Do not use timestamps,
random UUIDs or process-local counters as publication sequences. Values must stay
within the wire contract's safe integer range; exhaustion stops publication and
requires an explicit migration. A process restart never invents a new epoch.
Existing SQLite source epochs cannot simply be changed at startup.
Retain the counter even if an order is deleted and its identifier later reused.
Application database rollback requires reconciliation before publishing, not reuse
of an earlier counter against a newer ZooGlass store.

Store the complete immutable envelope, business-operation identity, expected
view/entity/field outcome and delivery state. Serialise once and retain those bytes
for retries. Do not rebuild the payload by reading the current order: it may now
be at a different revision. Business-command deduplication is a separate application
responsibility, so repeating a command cannot silently create another business change.

## Delivery, interruption and recovery

The minimal dispatcher has one outstanding publication at a time. Choose pending
rows in sequence order within each stream; block that stream behind an unresolved
row. Only this dispatcher may publish to the configured source streams. This bounds
ordering complexity and prevents later writes from advancing their retention floor
past an ambiguous publication. In this minimal recipe an unresolved row stops the
whole dispatcher, including other orders. Parking one blocked stream while serving
others would need an explicit per-stream scheduler and is outside this baseline.
Throughput and that availability trade-off are later design choices.

1. Commit the business change, counter and immutable pending row together. A failed
   transaction leaves none of them committed. Return business success separately
   from view-delivery status; do not keep the transaction open for a network receipt.
2. Send the retained envelope and correlate the response to the full stream identity
   and sequence. A socket write completing is not an acknowledgement.
3. Require `committed` with `reason: sqlite`, or a retained `duplicate` with
   `reason: alreadyCommitted`, for durable ingestion. Also inspect the required
   `order-status` target for `order-42` and its `order` field. Both must be accepted.
   Acceptance need not change a field. Unexpected, missing or legacy-null outcome
   evidence is unresolved under this stronger delivery policy.
4. Commit the successful receipt and resolved state to the application database.
   Only then may the dispatcher advance to the next row. Archive/prune resolved
   rows under an explicit application retention policy.

If ZooGlass commits sequence 17 and the connection drops before the receipt, the
row stays pending. Restart the dispatcher, resend its original bytes, obtain the
retained duplicate and record resolution. If the dispatcher crashes after receiving
the receipt but before marking the row resolved, the same recovery applies.
ZooGlass SQLite restart preserves identity and view state. Replacing its database
with an empty or older backup is a different recovery event: pause publishing and
reconcile the application/outbox and view baseline before resuming. A receipt does
not prove protection from database deletion or a mismatched restore.

A timeout or `failed` receipt leaves the row pending for bounded retry with backoff.
Close/reset the connection after ambiguous or mismatched delivery before another
attempt, so delayed receipts from an old attempt cannot resolve a later row.
After the retry budget is exhausted, retain it and alert; recovery is an explicit
operator action. A malformed or mismatched receipt also leaves it unresolved.
Do not automatically retry configuration, identity or capacity rejections forever.

| Outcome                                                             | Application action                                                                                                                            |
| ------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------- |
| `identityConflict`                                                  | Stop dispatch and investigate reused identity with different type/content. JSON key order or numeric spelling alone is not a conflict.        |
| `outsideRetention`                                                  | Stop dispatch and reconcile. A new sequence is not a safe generic retry.                                                                      |
| Unknown source/epoch, invalid envelope                              | Fix the producer/configuration contract; retain evidence.                                                                                     |
| Stream/history/progress capacity limit                              | Resolve the configured limit or workload; don't discard the row.                                                                              |
| Admitted publication with rejected/missing required target or field | Record ingestion separately from the unmet delivery requirement and stop dispatch. Repeating the identity returns the same original outcomes. |

A target failure may coexist with successful effects in other views. Repair must
explicitly decide whether a new publication representing current state is suitable.
It cannot assume an atomic rollback across views or replay the identity into a
newly registered view. Avoid a generic “skip and continue” button.

## Startup, changes and operating limits

For a new application, start with an empty database/view and publish each committed
change. For existing orders, use a separate bootstrap procedure: fence writes while
capturing current records and allocating their initial publications, then resume
writes with later sequences behind those rows. Large online snapshot/live handover
is outside this baseline and belongs in the database category design. A new view
starts empty; retained retries cannot backfill it.

This recipe publishes complete order-status values. A cancellation is an explicit
business status. An absent row or JSON null is not an implicit deletion of the
entity. History, retained facts and retraction require their own configured recipe.
Payload schema changes need compatible consumers and an explicit rollout; resending
an identity with a newly translated payload conflicts. View definitions are immutable.

Receipt-age freshness measures selected contribution age at ZooGlass, not when the
order changed at its source. Old outbox data can arrive now and look recently
received. Include application event time if needed and interpret it separately.
Required contributions can gate a view, but do not prove the completion of a
particular business request or delivery to every consumer.

Each distinct order consumes a source stream in ZooGlass's retained state.
`maxStreams` limits lifetime admitted source/epoch/entity tuples, not concurrently
open orders. Closing an order or pruning its resolved outbox row does not free a
stream. Set an admitted lifetime order bound and stop before exhausting it, or
plan an explicit rebuild/migration. This recipe supplies no stream retirement API.

Before implementation, choose finite outbox row/byte bounds, publication byte limit,
receipt timeout, retry budget/backoff, pending-age alert and resolved-row retention.
On outbox exhaustion this durable recipe rejects the business transaction rather
than accepting an unrecorded change. Graceful shutdown stops new dispatch and leaves
unresolved rows durable. A crashed dispatcher is recovered by restarting the sole
owner; multiple dispatchers require a separately designed claim/fencing mechanism.
Keep credentials out of rows and logs; log correlation IDs, status and pending age
without payloads or tokens. Use deployment controls to prevent a second publisher.

A memory-only variant can be useful for disposable views. Its `applied` receipt is
not durable across ZooGlass restart. It needs an application-controlled full rebuild
and a fresh baseline for consumers; it must not use the durable completion promise.

## What ZooGlass could provide

These are candidates for comparison with the remaining integration categories,
not a commitment to build a general connector framework.

| Candidate                          | Developer work removed                                                                                          | Boundary and cost                                                                                                                                     |
| ---------------------------------- | --------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------- |
| Small publication client           | Envelope validation, receipt correlation, retained bytes, bounded transport retry and typed unresolved outcomes | Caller supplies identity and durable state. Target-success policy stays explicit. Requires language choice, versioned protocol tests and maintenance. |
| Durable-outbox reference example   | A proven transaction/dispatcher/restart recipe rather than prose alone                                          | One selected database/language, with crash-boundary tests. It is not a portable transaction abstraction.                                              |
| Configuration and diagnosis recipe | Show source/view mappings, receipt decisions and pending delivery clearly                                       | Reuse existing config and explanation tools. Keep application business policy outside ZooGlass.                                                       |

The likely useful first pair is a small client plus one outbox example. The client
alone cannot close the business-commit/publish gap. Don't expose an API that accepts
an arbitrary payload, allocates a new sequence on retry and calls that reliable.
Compare this pair with broker and webhook needs before choosing the first delivery.

## Evidence required before calling this a verified guide

No new runtime capability is required for the bounded single-dispatcher recipe,
but its application-side implementation and these combined failure paths are not
yet demonstrated. Existing runtime tests are evidence for their own contracts only.

A runnable example must use a prepared ZooGlass JAR and real HTTP/WebSocket
interfaces. Check the view value, publication sequence, receipt identity and stored
outbox state against independent expectations. Cover ordinary delivery; concurrent
business writes; business transaction rollback; a lost receipt after commit;
dispatcher restart before and after recording resolution; ZooGlass SQLite restart;
rejected required target; retained conflicting payload; an outside-retention retry;
outbox and stream exhaustion; deleted/recreated order counters; and shutdown during
a pending publication. Verify that one blocked row prevents all later dispatch. Inject failures at
known boundaries rather than relying on sleeps. Check that a pending row never
silently disappears and that retries never allocate another identity. Construct the
outside-retention negative fixture by seeding a later sequence in the same stream
before replaying the stale row. The sole ordered dispatcher cannot normally evict
its own pending identity; elapsed time alone does not advance the retention floor.

Also verify protected listener placement and credential rejection, and demonstrate
that memory restart cannot satisfy the durable recipe. Backup replacement, online
bootstrap and multi-dispatcher failover remain explicitly unsupported by this example.

# Delivering every change to a downstream system

**Accepted design.** Start with one durable queue of changes to a configured view,
read by one trusted consumer through the embedded Java library. Build the
recording step in the shared runtime. Keep the standalone network API and
broker adapters separate until the crash and recovery contract is proven.
Existing releases deliver current state.

## Implementation status

The development library stores a versioned public snapshot in
the transaction that commits the view and receipt. It covers the fixed
profile below. The two order histories retain different fourth snapshots.
Killing the writer immediately before or after SQLite commit tests recovery
when the caller never received a receipt.

The [embedded worker guide](../../../zooglass/embedded/durable-output.md)
describes the unreleased pull API. Killing the owner on either side of the
acknowledgement commit tests that the same head or its exact successor
returns. [SQLite recovery](../../../zooglass/docs/sqlite-storage.md#output-store)
checks the retained suffix.

The [fulfilment worker](../../../examples/embedded-fulfilment/README.md)
replays both order histories into a separate database. The
[qualification report](../../../examples/embedded-fulfilment/qualification.md)
covers duplicate delivery, destination crashes and the cost of retaining
500 changes. Keep the reader embedded pending a concrete need for remote
access and a design for grants, worker ownership and failover. Standalone
clients still recover current state.

## When a snapshot is enough

An order screen can reconnect and display the latest inventory status. A
fulfilment service might also need to record every time a paid order gained
or lost a reservation, even while the service was offline. A snapshot alone
cannot answer that question.

Consider two histories for order 42. The order stays open and payment stays
paid. The consumer disconnects after version 3 and returns after version 5.

| Inventory | Before disconnect | While offline | On return |
| --- | --- | --- | --- |
| First run | held | reserved | held |
| Second run | held | unavailable | held |

The first history needs a reservation review and the second does not. Both end
with the same public state. Even the final version and source sequences agree.
Keep using the [existing consumer contracts](consumers.md) for a current-state
replica. Use the durable queue when an unseen intermediate **view change**
matters. Use the authoritative source log for every input attempt, including
events that never changed a view.

### What we observed

We ran both histories against a prepared standalone service, each on a new
SQLite file. The two before snapshots matched across runs, as did the two
after snapshots, comparing complete parsed WebSocket updates. An independent
HTTP read at version 4 confirmed different inventory values. This establishes
the recovery gap only. No output queue was present.

To reproduce with the [publication protocol](../../../zooglass/docs/publications.md)
and [SQLite](../../../zooglass/docs/sqlite-storage.md):

1. Use contract 2, 16 streams, identity window 32 and history limit 8. Define
   sources `orders`, `payments`, `inventory` in epoch `run`. For each, define
   one identically named `latestBySequence` field on `fulfilment` for type
   `updated`. Use envelope entity IDs. Require all three contributions with a
   pending limit of 8.
2. Publish to `order-42` in that order, each at source sequence 1, with
   `{"status":"open"}`, `{"status":"paid"}`, then `{"status":"held"}`.
   Check receipts and HTTP after each. Versions 1 and 2 were waiting with
   empty data. Version 3 was ready. Subscribe, capture the baseline and close.
3. Publish inventory sequence 2 with the middle value above and sequence 3
   with held. Repeat sequence 3 unchanged. The retry returned duplicate and
   the snapshot stayed at version 5. Stop cleanly, restart on the same file
   and resubscribe. Repeat with the other middle value on a separate file.

Prepared service JAR SHA-256 for this observation:
`db49ef2ffa5d9c63a69de2a97cbae408dc880ad0b0b95fd8a02153a672548fda`.
This was a local observation, not a release qualification or crash test.

## Decision and cost

| Approach | What survives an outage |
| --- | --- |
| HTTP, live WebSocket or an SSE wrapper around live updates | The latest readable snapshot. A transport reconnect cannot reconstruct missing values. |
| Application journal or broker send from a listener | Only what the listener successfully recorded. A crash after the view commit can lose the change. |
| Transactional outbox in ZooGlass | The exact public change and its source decision commit together. Unacknowledged changes consume storage and can eventually block writes. |

The design uses the last option. For example, a Java application can relay
these records to a separate fulfilment database. It owns that connection,
credentials and business rules. Embedded pull lets us test the contract
without adding a network-wide right to read every entity or acknowledge
someone else's work. A service-only deployment would still need a later
authenticated delivery interface. Neither [upstream adapter](kafka-and-rabbitmq-adapters.md)
provides one. SSE could carry records later, but reconnect IDs alone cannot
prove that a destination committed its work.

## First supported shape

- Opt in explicitly on a **new**, exclusively owned, unprotected SQLite store.
  Bind one named consumer to all entities of the sole startup view. Use
  independent, single-source `latestBySequence` fields, envelope entity IDs,
  and partial or required-contribution publication. Use untracked sources.
  Leave ordinary stores and all current subscription behaviour unchanged.
- Reject incompatible combinations before admitting work. In particular,
  exclude receipt-age timers, progress controls, facts, view registration,
  startup catalogue changes and importing existing state. These introduce
  other commit paths, catch-up or backfill decisions. No protected stores,
  memory, PostgreSQL, HA, multi-consumer fan-out or remote acknowledgement.
- The owner must trust the consumer with **every entity and every retained
  record** in this view. A per-entity viewer grant cannot imply that right.
  Protect the local files and destination. Log counts, sizes and error
  categories without payloads or credentials.

## What becomes a record

One record per new positive public version of a view/entity. Include status
and provenance changes even when the selected value stays the same. Include
waiting snapshots with exactly the public data exposed at that version.
Do not expose hidden contributions. A ready snapshot means fields are present,
not that an order may ship.

Use the final staged version change, not a receipt status, field flag or a
list of internally touched rows. No record for reads, initial subscriptions,
rejected publications, retained retries or internal changes with no public
version advance. A late input that changes public status still qualifies.
In this profile one publication produces at most one record.

Each record carries a format version, persistent feed ID, consumer name,
positive contiguous offset starting at 1, and the detached full public
snapshot including view, canonical entity, version, data, provenance,
publication sequences and status. Store the encoded bytes once and replay
them unchanged. Preserve exact numbers. Use checked counters and fail closed
before overflow. The pair (feed ID, offset) identifies the delivery. Offsets
follow local commit order across entities. They do not represent event time,
source sequence or view version. The first record starts with the first
eligible commit, with no synthetic baseline.

## Where the guarantee belongs

Today [ViewTransitions](../../../zooglass/src/main/java/io/zooglass/runtime/ViewTransitions.java)
distinguishes visible revisions from internal work.
[ViewCoordinator](../../../zooglass/src/main/java/io/zooglass/runtime/ViewCoordinator.java)
installs state before notifying listeners. A listener failure cannot undo
that commit. [SqliteState](../../../zooglass/src/main/java/io/zooglass/runtime/SqliteState.java)
owns the transaction and installs the image after commit.

1. Under the coordinator, stage reconciliation once. Project from the **new**
   image and its streams through the same defensive public projection used
   for reads. Prepare the bounded record and check capacity before installation.
2. Write view rows, stream identity and receipt, outbox row, tail and accounting
   in one SQLite transaction. Publish the in-memory state and return success
   only after commit. A publication receipt proves local admission, never
   downstream processing.
3. A storage or ambiguous commit failure stops the owner. Reopen, validate
   the queue and state together, and resolve the original publication identity
   within its retention window. A committed retry cannot append twice.
   Leave the existing live subscription queues intact. Do not use a listener
   or second SQLite owner to record output. Never call the destination or
   wait for queue space under the coordinator lock.

Use a distinct schema marker rejected by older binaries and ordinary opens.
Create the feed ID and pinned configuration atomically. Separate create from
reopen so a missing path cannot silently create a replacement feed. Reopen
requires the expected feed ID, consumer, policy and limits. Validate format,
identity, high-water marks, contiguous retained suffix, decoded records and
byte/count accounting. Fail closed on gaps or corruption. Recovery and
configuration paths must not advance a public view outside the recording
transaction. Prove that exclusion before broadening the profile.

## Read, apply, acknowledge

Use one serial worker per feed.

1. `peek()` returns the oldest unacknowledged detached record or empty.
   It never consumes or leases the row. One application-owned serial worker
   handles the feed. Repeated reads return the same head, even after restart.
2. In the destination transaction, check the pinned feed ID and next expected
   offset. Save the unique delivery key, replace the local snapshot and record
   any work or correction **in that same transaction**. On a duplicate, verify
   the saved identity and skip repeated work. Stop on a gap or conflicting
   content. Recheck current business conditions before irreversible action.
3. After the destination commits, call `acknowledge(feedId, offset)` for that head.
   Atomically advance the acknowledged prefix, prune the row and release its
   budget. A repeat for an already acknowledged positive offset in that feed
   succeeds without moving the head. Reject wrong feeds, invalid offsets and
   attempts to skip ahead. An uncertain acknowledgement needs reopen and
   inspection before continuing. Acknowledgement never changes a view.

A crash before the destination commit leaves the head available. A crash
after it but before acknowledgement can deliver the same record again.
This is **at least once** while the worker keeps retrying and both stores
remain recoverable. External calls need their own idempotency or destination
outbox. A later correction cannot retract a parcel already dispatched.

## Backlog and recovery limits

Require explicit positive record-count, encoded-byte and per-record limits,
with the individual limit no larger than the total. Include the complete
stored envelope in byte accounting. Bound encoding before allocating an
unbounded buffer. Expose head, tail, acknowledged position, pending count,
bytes, configured limits and refusal counts. Alert on sustained backlog.

- At capacity, reject the whole output-producing publication as temporarily
  full **before** consuming its identity, advancing floors or changing state.
  Drain and retry the identical input. A record too large even for an empty
  queue is a distinct rejection requiring operator resolution. Treat both
  as admission results so reads and acknowledgements still work.
- A small waiting snapshot can conceal a large order contribution. When
  inventory arrives, the first ready snapshot might exceed the individual
  limit. The previous waiting state remains committed. Draining cannot help.
  Correct or supersede the contributing data under the source contract, then
  retry the unresolved input with its original identity and content. If that
  is impossible, reconcile and bootstrap a new feed with larger limits.
- A retained duplicate and an input producing no record can still complete.
  The producer must pause the affected source stream at unresolved input
  to protect its retry window. Do not advance its upstream checkpoint.
- Never expire or overwrite pending rows. A poison head blocks successors.
  Repair the destination and resume. No skip, rewind or replay after pruning.
  Logical budgets do not reserve SQLite disk or WAL space.
- Ordinary restart keeps the feed ID. Copying, forking or restoring an older
  backup can reuse offsets. Exclude those operations from continuity. Fence
  the old producer, reconcile the destination separately and bootstrap a new
  feed identity before resuming. Never silently reset a cursor.

## Evidence required before adoption

1. Repeat both histories above. Expect five records each, two waiting, with
   distinct fourth snapshots. Verify the exact public snapshots independently,
   including status, hidden values, same-value newer publications and numbers.
   Interleave another entity, retries, ignored inputs and a no-output commit.
2. Kill the owner at controlled points before and after the SQLite commit,
   including before receipt delivery. Reopen the real file. Require both
   state and output or neither. Exercise duplicate retry, failed append,
   unavailable storage, incompatible opens and malformed retained suffixes.
3. Crash an independent destination before and after committing its inbox and
   work, and the owner on both sides of acknowledgement. Require the same
   head or the exact successor and one committed destination effect per key.
   Test wrong identities, repeated acknowledgements and attempts to skip.
4. Fill each limit exactly and exceed it. Demonstrate unchanged source and
   view state on rejection, drain without deadlock and retry. Check a small
   waiting snapshot becoming oversized at readiness, including rejection on
   an empty queue and recovery after a valid source correction. Compare latency,
   growth and recovery cost with output disabled. Verify unchanged ordinary
   SQLite, memory, live delivery and embedded lifecycle behaviour.

Do not add a broker connector or broaden admission until these checks pass.

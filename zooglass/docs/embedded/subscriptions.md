# Read snapshots and consume updates

Use `snapshot(viewId, entityId)` for a one-off read. The optional is empty for an
unknown view. A known view returns a snapshot even before that entity receives input:
it has a version-zero baseline and status, not proof that a business entity exists.
A positive-version view can also expose empty data while waiting for contributions.

`EmbeddedSnapshot` contains the view/entity IDs, a `long` version and the full JSON
envelope. The JSON preserves arbitrary payloads and exact numbers. Choose a decoder
that preserves those numbers where your application needs them. Returned snapshots
are detached from later updates and remain valid after the runtime closes.

## Open a subscription

A subscription follows one view/entity pair and begins with its current public
snapshot. Baseline capture and listener admission are atomic, so an update cannot
fall into a gap between them. Your application supplies the reader thread:

```java
try (var subscription = runtime.subscribe("summary", "order-42")) {
    var next = subscription.next(java.time.Duration.ofSeconds(5));
    if (next.isPresent()) {
        System.out.println(next.get().json());
    }
}
```

That snippet reads one snapshot and closes the handle. For an ongoing feed, repeat
`next` on an application-owned worker until your application asks it to stop or the
handle terminates. Process the returned snapshot outside the runtime call. The
library does not invoke an application callback under its reconciliation lock.

An empty result from `next` means timeout, not subscription closure.
`Duration.ZERO` polls. Negative durations and durations too large to represent in
nanoseconds are rejected. One reader may call `next` at a time; a second concurrent
reader receives `IllegalStateException`. Interruption throws `InterruptedException`
and leaves the handle usable. Let your worker's cancellation policy decide whether
to close it and stop.

## Bound delivery and handle termination

Configure `delivery.slowClient` as `disconnectOnOverflow`. Embedded queues accept
2–65,536 messages and 1–67,108,864 UTF-8 bytes. Defaults still apply when omitted;
choose explicit budgets for your application. `EmbeddedOptions` separately bounds
active subscription handles from 1 to 1,024. These limits do not bound retained view
state or snapshots that your application keeps after reading them.

An oversized baseline fails subscription opening without retaining a listener or
consuming a slot. Unknown views throw `IllegalArgumentException`; a full active
subscription allowance throws `IllegalStateException`. A baseline projection problem
throws `SnapshotProjectionException`. Failed handles release their slots automatically.

A terminal handle discards queued snapshots and wakes waiting readers.
`SubscriptionClosedException.reason()` preserves its first reason:

| Reason | Response |
| --- | --- |
| `CLOSED` | Application closed this handle. Stop its reader. |
| `RUNTIME_CLOSED` | Owner shut down. Follow the application's lifecycle decision. |
| `RUNTIME_FAILED` | Recover the owner/store before attempting another subscription. |
| `OVERFLOW` | Reader fell behind the queue budget. Reconsider consumption/bounds, then open a fresh subscription. |
| `SNAPSHOT_TOO_LARGE` | Increase the byte budget or reduce view size before reopening. |
| `PROJECTION_FAILED` | Investigate projection failure; a new subscription obtains current state if the problem is resolved. |

An already claimed snapshot may still be processed after closure; closure prevents
new claims, not application work already in progress. Coordinate reader shutdown
with the runtime owner if your application needs a precise stop boundary.

A new subscription starts from current state, not from the missed update. Accept
its baseline even if a restarted or restored store has a lower version. Each update
is a complete snapshot: replace displayed state, rather than merging fields and
accidentally keeping values that disappeared. This feed has no durable replay cursor.

For a complete runnable HTTP integration, see [the embedded web application](web-application.md).

## Connect to an application endpoint

To expose an embedded view over HTTP, your application's handler authenticates the
caller, authorises the requested resource and calls `snapshot`. Define how an unknown
view, runtime failure and waiting view map to your own HTTP contract. Do not return
internal exception text to the caller.

For a browser stream, the application owns the WebSocket or other streaming endpoint.
Authorise before opening a subscription, consume it on an owned worker, and close the
handle when the connection ends. Bound the network queue as well as the ZooGlass
queue; moving each snapshot into an unbounded application queue defeats the bound.
Network writes should not run on the publication path.

The host must enforce access renewal/revocation and clear protected data as needed.
The embedded library trusts its caller and does not install the service's access
policy. If you want the existing HTTP/WebSocket and protected-listener contract,
use the standalone service and its [browser guide](../service/browser.md).

## Keep every change while a worker is offline

A paid order can move from held to reserved and back to held between two
reads. A new subscription shows held. If a fulfilment worker must review
the reservation and its withdrawal, use a durable output feed. ZooGlass
stores each public revision in the same SQLite transaction as the view.
The feed includes waiting snapshots and status changes. An input that
produces no new public revision adds nothing.

Use one trusted application, one serial worker and a **new** SQLite file.
The worker sees every entity in the view. The standalone service and the
browser client do not expose this feed.

### Try a restart

Start with the [Java quick start](getting-started.md). Keep its configuration,
order and payment. Replace the block starting at `var options = persistent`
through the end of the original try block with the following code. Run the
program with a new SQLite path, for example `state/feed.sqlite`.

```java
var options = EmbeddedOptions.sqlite(Path.of(args[0]), 1);
var limits = new io.zooglass.embedded.EmbeddedOutput.Options(
        "fulfilment", 1000, 16_777_216, 65_536);
java.util.UUID feedId;
try (var runtime = EmbeddedRuntime.createWithOutput(configuration, options, limits)) {
    feedId = runtime.output().status().feedId();
    System.out.println(runtime.publish(order));
    System.out.println(runtime.publish(payment));
}

try (var runtime = EmbeddedRuntime.reopenWithOutput(configuration, options, limits, feedId)) {
    var feed = runtime.output();
    while (true) {
        var pending = feed.peek();
        if (pending.isEmpty()) break;
        var change = pending.orElseThrow();
        System.out.println(change.json());
        feed.acknowledge(change.feedId(), change.offset());
    }
    System.out.println("Pending: " + feed.status().pendingRecords());
}
```

The first owner closes before any reads. The second sees offset 1 with
waiting status and empty data, then offset 2 with both contributions.
The final count is zero. Acknowledgement removes a record permanently.
Use another fresh path to repeat the example.

### Commit the work before acknowledging

The walkthrough keeps the feed ID in memory across two opens and prints
each change. In an application, save the ID independently at the destination
**before** accepting input. On restart, reopen with that ID and the original
configuration, consumer name and limits. Stop if the store is missing or
mismatched. Creating a replacement would lose outstanding changes.

1. Read the head with `peek()`. It stays available until acknowledged.
2. In one destination transaction, record the feed ID and offset alongside
   the snapshot and the resulting work. Offsets start at 1 and span all
   entities. Stop on gaps or conflicting content.
3. Once that transaction commits, acknowledge the head. A crash in between
   can deliver it again. Check the saved envelope and skip repeated work
   before acknowledging the duplicate. An external action such as booking a
   shipment needs its own protection against repetition.

If acknowledgement fails with `RuntimeUnavailableException`, close the
owner, reopen and inspect `status().acknowledged()`. Repeating an already
committed acknowledgement for the same feed is safe. Never run two copies
of a store or resume an old backup under the same feed ID. Reconcile the
destination and start a new feed after a restore.

### Size the feed

The example allows 1,000 pending records, 16 MiB in total and 64 KiB per
UTF-8 envelope. Allow extra disk space for SQLite. Monitor `pendingRecords()`
and `pendingBytes()` on the output status.

- On `outputFull`, pause the source, drain records and retry the same input.
- On `outputRecordTooLarge`, even an empty queue cannot accept the revision.
  Correct the contributing data if possible or plan a new feed with larger
  limits. Keep the original checkpoint until the input is resolved.

This mode supports one fixed view with independent `latestBySequence`
fields, envelope entity IDs and untracked sources. Choose partial publication
or required contributions. Timers, facts, progress tracking, dynamic registration
and protected stores are outside this mode.

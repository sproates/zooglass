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

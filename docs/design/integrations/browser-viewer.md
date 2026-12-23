# A browser client for live ZooGlass views

Accepted design for the standalone [snapshot protocol](../client-delivery.md)
as shipped in 0.1.4. The [browser module](../../../clients/browser/README.md) implements
the fixed-group design. Order and Sports use it for public subscriptions.
The [qualification report](../../verification/2026-12-23-browser-viewer.md)
covers Fleet, browser versions, startup and remaining application code.
For a direct socket example see the [plain WebSocket walkthrough](../../../zooglass/docs/service/browser.md).

An order page shows the order summary and a delivery panel. After the laptop
wakes, the summary comes back empty. Tracking takes another second to arrive.
The page should remove the old payment details immediately, keep the panel in
a waiting state and show the courier when tracking arrives. If the courier's
last report is stale, the panel should say so even with a healthy connection.

Give the application a small browser module that owns that subscription
lifecycle. The application decides how to present each result. ZooGlass
continues to choose contributions, evaluate freshness and maintain views.

## A screen with two subscriptions

Ship a browser ES module with TypeScript declarations from `clients/browser/`.
The import below assumes a locally built module. Registry publication and
versioning are separate decisions. This screen uses the [Order demo's two
views](../../../workbench/src/demos/orders/configuration.ts). For the service
walkthrough, use just `order-summary` and `order-42`.

```js
import { createViewer } from "./browser/zooglass-browser.js";

const viewer = createViewer({
  access: "open",
  resources: [
    { viewId: "order-summary", entityId: "order-1" },
    { viewId: "order-tracking", entityId: "order-1" }
  ]
});

function paint() {
  const state = viewer.getState();
  const [summary, tracking] = state.resources;
  showConnection(state.connection, state.issue);
  if (summary.current) showOrder(summary.current.data, summary.current.status);
  else clearOrder();
  if (tracking.current) showDelivery(tracking.current);
  else clearDelivery();
}

const stopListening = viewer.subscribe(paint);
viewer.start();

// When leaving the screen
function unmount() {
  viewer.dispose();
  stopListening();
}
```

The display functions belong to the application. Each render replaces all
previous values, including missing fields and markers. A single-resource
screen supplies one entry. A dashboard can render each entry independently
or wait until `pendingCount` reaches zero while the connection is open.
Receiving every baseline gives no common transaction time across views.

## One owner and one store

A viewer owns one immutable, ordered list of distinct (view ID, entity ID)
pairs, one access context and at most one active socket. Validate and copy
options before opening anything. Keys are exact string pairs, never joined
with a delimiter. Reject empty lists, blank IDs and duplicates. No global
cache, connection pooling or hidden sharing between components. A parent
can share a viewer with its children. Changing the list, endpoint, user or
tenant requires disposing the old viewer and constructing a new one.

| Operation | Contract |
| --- | --- |
| `getState()` | Return the same immutable object until a change. Unchanged resource entries retain their identity so a component can skip unrelated redraws. |
| `subscribe(listener)` | Register a synchronous change notification and call it immediately. Return an idempotent removal function. Removing a listener leaves the viewer running. |
| `start()` | Move from idle to connecting. Return immediately. A second start while running is a no-op. Reject start after exhaustion, stop or disposal. |
| `retry()` | Start a new bounded attempt budget only after open-mode exhaustion. Reject other states. |
| `dispose()` | Retire callbacks and timers, close the socket, clear all data, notify once and release listeners. Repeated disposal is harmless. Only reading the final state and cleanup remain valid. |

Notifications carry no snapshot argument. Read the latest state inside the
listener, including inside a deferred animation frame. Commit the whole state
before notifying. Isolate listener exceptions and report a sanitised diagnostic
without snapshot contents. Snapshot the listener list for dispatch, skip removed
listeners and stop an obsolete dispatch if a listener disposes the viewer.
Disposal always wins, including during notification. A slow listener blocks the
browser, so schedule expensive drawing separately. Never delay clearing behind
a scheduled paint.

### What a page can observe

| Value | Meaning |
| --- | --- |
| `connection` | `idle`, `connecting`, `open`, `recovering`, `exhausted`, `stopped` or `disposed`. Open means the socket opened. |
| `issue` | Null or a stable reason such as `transport`, `timeout`, `overload`, `accessDenied`, `accessUnavailable`, `policy`, `size`, `capacity`, `request` or `protocol`. Never expose raw server errors, credentials or payloads. |
| `resources[i]` | Original IDs, phase (`pending`, `awaitingAck`, `awaitingBaseline`, `current` or `cleared`), `current` and `saved`. Snapshot slots are nullable and mutually exclusive. |
| `pendingCount` | Number of requested resources without a current snapshot, including during recovery. |
| `current.status` | Server publication state, missing fields, required contributions, field freshness, fact metadata and input progress. A current snapshot can have empty data or be waiting for contributions. |

Entries start pending. A lost attempt moves all entries to cleared in one
notification. A new attempt starts them pending again, preserving only eligible
saved data. Use recovering during backoff, connecting during the next handshake
and open once it succeeds. Clear the previous issue on success. Notify once per
accepted snapshot before processing the next message, even when only status
changes. This lets a demo observe each first snapshot before batching redraws.

Keep complete `data`, `provenance`, `publicationSequences`, `status`, IDs and
`version` together. Preserve missing versus null, empty history, absent fact
sequences and status-only changes. For example, read
`current.status.fields.delivery?.freshness` and
`current.provenance.delivery?.sourceId` independently. Never infer freshness
from the browser clock or reconstruct scores by counting events.

## Subscription and recovery rules

1. Open the socket on `start()`. Issue one subscribe command at a time in list
   order. Require a matching `subscribed` with `recovery: "freshSnapshot"`,
   then the first matching `view-update` before sending the next command.
   Continue accepting updates for already current pairs meanwhile. Serial
   startup costs a round trip per pair but keeps one pending request and no
   unbounded command queue.
2. Replace the entire entry on a valid baseline, even at version zero, equal
   to or below a previous connection's version. Then require a strictly greater
   version for that pair on that subscription. Gaps are valid. Reject unknown
   pairs, early updates, duplicate acknowledgements, unsupported recovery,
   malformed messages and regressing or repeated versions. Stop the viewer on
   protocol failure. Never patch a partially validated object into the store.
3. On loss invalidate the attempt before closing it. Cancel timers and reject
   all late events, including old close handlers and delayed retry callbacks.
   Reset every pair together. Default to clearing both slots. Only an open
   viewer with explicit `retainOnDisconnect: true` may expose a last-known
   snapshot as `saved` during retry or exhaustion. Preserve it across failed
   attempts until that pair receives a replacement. Clear on terminal errors
   and disposal. No persistent storage.
4. An open viewer retries transport failure, startup timeout and overload
   (1013) within the limits below. A generic browser error can precede a
   more specific close in open mode. Invalidate data immediately, wait up to one second for that
   socket's close code before classifying it, and decide once. The retired
   socket may supply only this close code, never another update. A close without
   a preceding error is handled directly. Oversize (1009), policy (1008),
   access errors, invalid requests, local capacity and protocol failures stop
   the whole viewer. Never guess an HTTP status from an opaque upgrade failure.
5. Each retry starts at the first pair. Reset the recovery budget only after
   all baselines have arrived. Exhaustion requires explicit retry. A stopped
   viewer requires disposal and replacement. No replay, HTTP fallback, durable
   stream or guarantee that a silent network failure is detected within a
   particular time. A quiet view is legitimate.

The [standalone server](../../../zooglass/src/main/java/io/zooglass/delivery/SnapshotBroadcaster.java)
can return an error without a resource ID. Stop the group on any such error,
including an unknown view. Do not infer which row failed from message text.
Use separate viewers when independent failure or access boundaries matter.

## Protected pages

Require the caller to choose `access: "open"` or `access: "protected"`.
This selects client behaviour. The server enforces access. Open mode is for
public data only and defaults to same-host `/views/live` using the page's
secure or insecure WebSocket scheme. Protected mode requires an HTTPS page,
a trusted WSS viewer URL in `endpoint` and a synchronous `onClear` callback.
Support a configured viewer origin under the service's [allowed Origin and session-cookie
rules](../../../zooglass/docs/access-policy.md). Reject URL credentials, query
strings, fragments and insecure downgrade. Use trusted application configuration,
never an endpoint supplied by a page parameter. Login and cookie issuance belong
to the host. The client has no operator, bearer-header or publication API.

Reject `retainOnDisconnect: true` in protected mode. On any protected
interruption, timeout, access uncertainty, refusal or disposal,
retire the attempt and clear the entire store synchronously. Invoke `onClear`
before ordinary notifications, even with no listeners. The host cancels pending
draws and clears DOM, charts, selection, cached copies and derived data. A throwing
hook cannot prevent cleanup. No library can erase data already copied by the app.
Stop on loss, with no automatic retry or saved state. After checking the session
the host can create a new viewer and obtain fresh admission. Distinguish explicit
`accessDenied` and `accessUnavailable` errors from a policy close or generic loss.
Dispose before logout or identity changes. The browser can only respond to
observable loss, never promise instantaneous knowledge of server revocation.

Keep document visibility outside the core. Supply a lifecycle example which
disposes on page hide, re-creates on return and handles restored pages without
duplicate connections. Protected hosts must also clear on suspension signals
they observe and reassess access before showing data again. The browser may
freeze without warning. Do not promise erasure of browser-managed page images.

## Proposed first limits and compatibility

Start with fixed limits so application developers can try the client without
tuning it. Measure them against the examples before advertising support.

- Up to 32 resources, 1 KiB UTF-8 per ID, 1 MiB per incoming text message
  and 8 MiB total retained snapshot wire bytes across current and saved slots.
  Subtract the replaced entry when checking the total. One incoming candidate
  can be in validation. Reject binary input and oversize or over-budget state.
  Browser WebSocket delivers whole messages before validation. These bounds
  cannot cap browser buffers, decoded heap, app copies or network arrival rate.
- Maximum JSON depth 64, 4,096 digits per numeric token and expanded value,
  and a 1 MiB expanded JSON byte budget per message. Reject duplicate keys,
  malformed Unicode and invalid envelopes. Use safe dictionary access for
  arbitrary field IDs. Decode protocol integers exactly as `bigint` within
  their wire ranges, preserving nullable values. Keep payload numbers as
  immutable decimals with canonical `.text`. Provide checked conversions for
  safe integers and explicit approximate display numbers. Never silently round
  versions or assume JavaScript number precision for money. Validate application
  payload shapes in the application.
- Open timeout 10 seconds, 10 seconds per acknowledgement/baseline pair,
  30 seconds total from start or loss to the last baseline, including retries.
  An explicit retry starts a fresh 30-second window.
  Up to five additional attempts after the initial failure with delays of
  250, 500, 1,000, 2,000 and 2,000 ms. The earlier bound wins. Use elapsed
  monotonic time and check expiry on callbacks as well as timers. On a
  suspended page timers may run late. Never infer service freshness from them.

Target modern browsers with native WebSocket, ES modules, BigInt and TextEncoder.
The [shared exact codec](../../../clients/node/src/lossless.ts) uses TextEncoder
for browser-safe byte counts. Preserve Node behaviour
with shared conformance vectors and verify an ordinary browser import without
Node globals, runtime dependencies on demos or Workbench, or a bundler.
Check the [HA client's numeric conventions](../../../workbench/docs/ha-client.md)
without adopting its separate protocol or failover guarantees.

## How to decide whether to ship it

| Step | Proof required |
| --- | --- |
| 1. Browser module and store | Load the built module in a plain page. Exercise exact values above 2^53, malformed inputs, limits, listener teardown, one pair and interleaved pairs against scripted sockets. Verify the existing Node codec still passes its contracts. |
| 2. Recovery and access | Test timeout/close races, exhaustion, disposal during backoff, stale callbacks, 1008/1009/1013, denial and loss while a repaint is queued. Exercise real open and protected viewers against a prepared ZooGlass service. Check visible and hidden clearing and a fresh session. |
| 3. Adopt and compare | Replace both [Order](../../../demos/order-tracker/src/app.ts) and [Sports](../../../demos/live-sports/src/app.ts) loops. Verify 12 and 9 pairs, status-only changes, page restoration, saved labels, restart with a lower or empty baseline and no mixing between runs. Keep simulator controls and recovery witnesses in the demos. |
| 4. Independent acceptance | Exercise [Fleet](../../../demos/vehicle-tracker/src/fleet/model.ts) data with independent per-pair recovery and removed markers. Retain the existing command-driven Fleet harness. Verify the standalone example and demos in Chromium, Firefox and WebKit, document actual supported versions, and compare remaining application code and startup time. |

Keep the original demo tests as independent witnesses. Adapt exact payload
numbers at the domain boundary and preserve existing Workbench observation
formats. Keep the Order recovery witness separate from display state. It needs
the first snapshot for each pair on a new connection, even if an update arrives
before the last baseline. The proof fails if applications still need parallel baseline sets,
socket timers or protocol parsing, or if the new package requires demo code.
Reconsider serial startup if the twelve-pair example cannot meet its existing
startup expectations. Record any compatibility gaps before wider adoption.

Defer changing subscription lists in place, sharing sockets across viewers,
framework bindings, widgets, HTTP reads, SSE, HA routing and registry release.
The first decision is whether this interface removes useful work from a plain
browser application and two existing demos.

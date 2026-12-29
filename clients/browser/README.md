# Live ZooGlass views in a browser

Use this experimental ES module to display live views from the standalone
service. A viewer keeps the latest snapshot for each requested view and entity.
One page can show an order as soon as it arrives while tracking is still loading.

Use **open** for public data with automatic recovery. For views that require
a session, use **protected** and supply a synchronous clearing function.
The server enforces access. The client controls what the page retains when
the connection ends.

## Install

```sh
npm install --save-exact @zooglass/browser@0.1.6
```

The [browser guide](https://zooglass.io/documentation/0.1.6/service/browser-client/)
shows how to subscribe to a view and includes a ZIP for sites that serve
JavaScript directly. Both downloads include TypeScript declarations.

## Browser support

Target Chrome and Edge 120+, Firefox 121+, Safari 17+ and iOS/iPadOS 17+.
The viewer uses native modules, WebSocket, BigInt, TextEncoder and monotonic
timers. Explicit endpoints also need `URL.canParse`. Protected pages need
HTTPS and WSS. Applications own their browser support checks.

The [qualification report](../../docs/verification/2026-12-23-browser-viewer.md)
lists the actual Chromium, Firefox and WebKit versions tested, the limits of
that evidence and the cost of starting a group of subscriptions.

## Try the order page

Use Node.js 26, JDK 25 and a [downloaded service JAR](https://github.com/sproates/zooglass/releases/tag/v0.1.6).
From the repository root, adjust the JAR location and run the following.

```sh
npm ci --prefix workbench
npm run build:viewer --prefix workbench
java --enable-native-access=ALL-UNNAMED -jar "$HOME/Downloads/zooglass-0.1.6.jar" \
  --server.address=127.0.0.1 --server.port=8080 \
  --zooglass.config="file:$PWD/zooglass/docs/examples/configuration/orders-memory.json" \
  --spring.web.resources.static-locations="file:$PWD/clients/browser/dist/"
```

Open [the order page](http://127.0.0.1:8080/index.html). On a fresh service,
**open · waiting** means the page has a snapshot and the order still needs
contributions. In another terminal at the repository root run

```sh
node zooglass/docs/examples/configuration/run-example.mjs orders
```

The page shows the order, payment and delivery. The primary courier takes
priority over the backup. Leave the page open to see delivery become stale.
Choose **Disconnect** to clear the page. Stop the service with Ctrl+C.

## Prepare local downloads

After installing the Workbench dependencies, use Python 3.11+ and Node 26
with npm to prepare both archives. The example version `0.0.0` is for local
testing. Choose a new output directory for each run.

```sh
python3 clients/browser/release/prepare.py --version 0.0.0 --output /tmp/zooglass-browser
```

- In a separate application, run
  `npm install /tmp/zooglass-browser/zooglass-browser-0.0.0.tgz` and import
  `createViewer` from `@zooglass/browser`. TypeScript declarations are included.
- For a plain page, unpack `zooglass-browser-0.0.0.zip`. Use the extracted
  directory instead of `clients/browser/dist/` in the service command above.
  Keep the two module directories together.

The [distribution plan](../../docs/design/integrations/browser-distribution.md)
describes how these local archives fit into a future release. Preparation
writes `SHA256SUMS` alongside the archives and never publishes them.

## Add a viewer to a page

Serve the contents of `dist/` together, keeping its directory structure.
The [example](example/index.html) uses a native module script. Workbench
supplies the build tools. The browser needs neither a bundler nor Node.js.

```js
import { createViewer } from "./browser/zooglass-browser.js";

const viewer = createViewer({
  access: "open",
  resources: [{ viewId: "order-summary", entityId: "order-42" }],
});

const output = document.querySelector("output");
const unsubscribe = viewer.subscribe(() => {
  const { connection, issue, resources } = viewer.getState();
  const { current } = resources[0];
  const delivery = current?.data.delivery?.state;
  output.textContent =
    typeof delivery === "string"
      ? delivery
      : (issue ?? current?.status.publication ?? connection);
});
viewer.start();

function unmount() {
  viewer.dispose();
  unsubscribe();
}
```

- The default socket connects to `/views/live` on the page host using WSS
  on HTTPS pages. Supply an absolute `endpoint` from trusted configuration
  for another host. Check the service's allowed origins. Keep credentials,
  query parameters and fragments out of the URL.
- Supply 1–32 distinct pairs in display order. Each ID can use up to 1 KiB
  of UTF-8. A viewer requests one pair at a time and waits for its
  acknowledgement and first snapshot before requesting the next. Earlier
  pairs keep updating. An open socket with `pendingCount === 0` has a
  snapshot for every pair. Each snapshot has its own version.
- `subscribe` calls the listener immediately and synchronously on changes.
  Read the immutable state on each call. Unchanged entries keep their
  identity. Removing a listener leaves the connection running. Dispose
  when the screen goes away or its list changes.
- Render each snapshot as a replacement, even if data is empty or only
  status changed. Check `status.fields`, `status.inputs`, `provenance`
  and `publicationSequences` for freshness, progress and source evidence.
  Check the shape of application data before displaying it.
- Protocol integers such as `version` are `bigint`. Payload numbers are
  `Decimal` objects. Use `.text` for exact display, `toSafeInteger(value)`
  for small integers and `approximate(value)` when rounding is acceptable.
  The conversions throw for unsafe integers and non-finite results respectively.

## Recover a public screen

When a connection breaks, every `current` slot clears immediately. Render a
reconnecting indicator while the viewer is `recovering` or `connecting`.
The viewer starts again at the first pair. Each new baseline replaces the
previous result even if the version is lower or the data is empty.

By default the viewer drops all old data. Set `retainOnDisconnect: true`
only for public data you want to label as **last known**. Read `entry.saved`
separately from `entry.current`. Each saved result survives failed attempts
until its own baseline arrives. Stopping or disposing removes both.

Transport errors, startup timeouts and overload allow up to five further
attempts after 250 ms, 500 ms, 1 s, 2 s and 2 s. A generic socket error
allows up to one second for a more specific close code. A policy or size
close, access refusal, invalid request, protocol error or capacity failure
stops the viewer. Read `issue` for the reason. A silent network loss may
take time to detect.

Only a full set of baselines resets the recovery budget. Once `exhausted`,
offer a button that calls `viewer.retry()`. A `stopped` viewer requires
disposal and replacement. The [order page](example/index.html) shows how to
dispose on page hide and recreate once on return.

## Clear a protected screen

Use an HTTPS page and a trusted WSS URL. Your application establishes the
[session cookie and allowed origin](../../zooglass/docs/access-policy.md).
Create a viewer after checking the session. Never supply the endpoint from
a page parameter.

```js
function showOrder(endpoint, output) {
  let frame;
  const viewer = createViewer({
    access: "protected",
    endpoint,
    resources: [{ viewId: "order-summary", entityId: "order-42" }],
    onClear() {
      cancelAnimationFrame(frame);
      output.replaceChildren();
    },
  });
  viewer.subscribe(() => {
    if (!viewer.getState().resources[0].current) return;
    cancelAnimationFrame(frame);
    frame = requestAnimationFrame(() => {
      const { current } = viewer.getState().resources[0];
      if (current) output.textContent = current.status.publication;
    });
  });
  viewer.start();
  return viewer;
}
```

On loss, refusal, timeout or disposal the store clears, then `onClear` runs
synchronously before listeners. Clear hidden inputs, charts, cached copies and
derived values there too. Protected viewers never retry or retain snapshots.
Dispose before logout, user changes, page hide or observed suspension. Recheck
access before creating a new viewer on return. The browser may freeze without
warning and keep its own page image. The viewer can only react to observed loss.

## Limits

Startup allows ten seconds to open, ten seconds per acknowledgement and
baseline together, and thirty seconds overall from start, loss after a full set of baselines, or explicit retry. Text and expanded JSON each
have a 1 MiB limit per message. The parser allows 64 levels and 4,096 digits
per token and expanded number. Retained snapshots share an 8 MiB wire budget.
These limits exclude browser buffering and copies held by the application.

## Source map and checks

```mermaid
flowchart LR
  Page[Page] -->|Create and start| Viewer[zooglass-browser.ts]
  Viewer -->|Validate configuration| Options[options.ts]
  Viewer -->|Start or retire| Attempt[attempt.ts]
  Viewer -->|Schedule recovery| Alarm[alarm.ts]
  Attempt -->|Enforce deadlines| Alarm
  Attempt <-->|WebSocket| Service[Standalone service]
  Attempt -->|Validate messages| Protocol[protocol.ts]
  Protocol -->|Parse exact values| Codec[Shared lossless.ts]
  Attempt -->|Commit snapshots| Store[store.ts]
  Viewer -->|Manage recovery and clearing| Store
  Store -->|Change notification| Page
```

The build emits JavaScript and TypeScript declarations. It compiles the
[shared decimal codec](../node/src/lossless.ts) into the output alongside
the viewer. Run `npm run test:viewer --prefix workbench` for scripted sockets.
After `npm run build:viewer --prefix workbench`, run
`python3 clients/browser/release/test_distribution.py` to compare archives
and install the package offline in a temporary application.
The [standalone check](../../workbench/test/browser/browser-viewer.test.ts)
loads the actual page with a prepared service JAR in all three engines.
The [protected check](../../workbench/test/browser/browser-viewer-protected.test.ts)
uses a real TLS service, test authority and a [page with deferred rendering](../../workbench/test/browser/support/protected-viewer.html).
The [Fleet check](../../workbench/test/browser/browser-viewer-fleet.test.ts)
uses a scripted connection to verify that saved markers and routes are
replaced independently on the real map.

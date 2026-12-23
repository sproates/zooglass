# Live ZooGlass views in a browser

Use this experimental ES module to display public views from the standalone
service. A viewer keeps the latest snapshot for each requested view and entity.
One page can show an order as soon as it arrives while tracking is still loading.

This first implementation supports **one connection to an open service**.
A disconnect clears every result and stops the viewer. Reload the example to
connect again. Use public data only. Protected sessions, automatic recovery and
retained snapshots are [planned separately](../../docs/design/integrations/browser-viewer.md).
There is no registry package yet.

## Try the order page

Use Node.js 26, JDK 25 and a [downloaded service JAR](https://github.com/sproates/zooglass/releases/tag/v0.1.4).
From the repository root, adjust the JAR location and run the following.

```sh
npm ci --prefix workbench
npm run build:viewer --prefix workbench
java --enable-native-access=ALL-UNNAMED -jar "$HOME/Downloads/zooglass-0.1.4.jar" \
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
- A stopped viewer exposes a short `issue` and clears every pair together.
  A generic socket error ends this attempt as `transport`, even if a more
  specific close follows. Dispose and create a new viewer to start again.

Startup allows ten seconds to open, ten seconds per acknowledgement and
baseline together, and thirty seconds overall. Text and expanded JSON each
have a 1 MiB limit per message. The parser allows 64 levels and 4,096 digits
per token and expanded number. Retained snapshots share an 8 MiB wire budget.
These limits exclude browser buffering and copies held by the application.

## Source map and checks

```mermaid
flowchart LR
  Page[Page] -->|Create and start| Viewer[zooglass-browser.ts]
  Viewer -->|Validate configuration| Options[options.ts]
  Viewer <-->|WebSocket| Service[Standalone service]
  Viewer -->|Validate messages| Protocol[protocol.ts]
  Protocol -->|Parse exact values| Codec[Shared lossless.ts]
  Viewer -->|Commit changes| Store[store.ts]
  Store -->|Change notification| Page
```

The build emits JavaScript and TypeScript declarations. It compiles the
[shared decimal codec](../node/src/lossless.ts) into the output alongside
the viewer. Run `npm run test:viewer --prefix workbench` for scripted sockets.
The [Chromium test](../../workbench/test/browser/browser-viewer.test.ts)
loads the actual page with a prepared service JAR in the browser suite.

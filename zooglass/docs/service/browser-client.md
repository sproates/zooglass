# Show a live order in a browser

Open an order page before the first event arrives. As the shop, payment
provider and couriers send updates, the page shows what ZooGlass knows
about the order. The browser client manages the WebSocket connection
and subscriptions. Your page decides how to display each snapshot.

Use the **static ZIP** to try the working page without a build step.
Choose the **npm package** for an application with a bundler. Both contain
the same JavaScript modules. If you want to handle messages yourself,
follow the [WebSocket walkthrough](browser.md).

## Run the Orders page

You need Java 25 for the service and Node 26 to send the example events.
Follow the [service installation steps](getting-started.md) and stop any
service already using port 8080. Put the browser ZIP beside the extracted
service directory. From inside that directory, run these commands in a
POSIX shell.

```sh
unzip ../zooglass-browser-{{version}}.zip -d viewer
java --enable-native-access=ALL-UNNAMED -jar zooglass-{{version}}.jar \
  --server.address=127.0.0.1 --server.port=8080 \
  --zooglass.config="file:$PWD/examples/orders-memory.json" \
  --spring.web.resources.static-locations="file:$PWD/viewer/"
```

Open [the order page](http://127.0.0.1:8080/index.html). On a fresh
service, **open · waiting** means the page has its first snapshot. The
order needs both order and payment data before ZooGlass can show it.
In a second terminal in the same service directory, run

```sh
node examples/run-example.mjs orders
```

Watch the delivery field. The primary courier takes precedence over the
backup. Leave the page open for 30 seconds after the last courier update.
The delivery becomes stale and its last value stays visible. Choose
**Disconnect** to clear the page. Stop the service with Ctrl+C.

This example allows unauthenticated access on loopback. Serve only the
extracted viewer directory. Keep its `browser/` and `node/` folders together.
The latter supplies the number decoder. The page runs entirely in the browser.

## Add the viewer to your application

Install the matching tarball in your project. The package includes TypeScript
declarations and has no runtime dependencies.

```sh
npm install ./zooglass-browser-{{version}}.tgz
```

Add `<output id="delivery"></output>` to your page. Run the following module
after the element exists. For a plain page beside the ZIP's `index.html`,
replace the import path with `./browser/zooglass-browser.js`.

```js
import { createViewer } from "@zooglass/browser";

const output = document.querySelector("#delivery");
const viewer = createViewer({
  access: "open",
  resources: [{ viewId: "order-summary", entityId: "order-42" }],
});

viewer.subscribe(() => {
  const { connection, issue, resources } = viewer.getState();
  const { current } = resources[0];
  const state = current?.data.delivery?.state;
  output.textContent = typeof state === "string"
    ? state
    : (issue ?? current?.status.publication ?? connection);
});
viewer.start();
```

The client connects to `/views/live` on the page host. If the service runs
elsewhere, supply a trusted absolute WebSocket URL as `endpoint` and allow
the page origin on the service. The listener runs immediately and on each
change. Replace the displayed value even when the snapshot disappears.
Call `viewer.dispose()` when removing the screen. Create a new viewer on return.

## Read more than one view

Supply up to 32 distinct view and entity pairs. Results stay in request
order. The viewer waits for each subscription's first snapshot before
requesting the next. You can display the first result immediately. When
the connection is open and `pendingCount` reaches zero, all pairs have a
snapshot. Each has its own version.

For a delivery label, read `current.status.fields.delivery?.freshness` and
`current.provenance.delivery?.sourceId` alongside the value. A change in
freshness can matter even if the text stays the same. Protocol integers
such as `version` are `bigint`. Payload numbers are `Decimal` objects.
Use their `.text` for exact display.

## Recover a public screen

When the connection breaks, the viewer clears each `current` snapshot
and tries to reconnect. Accept the new baseline even if it is empty or
has a lower version. To keep a last known reading for public data, set
`retainOnDisconnect: true` and label each `saved` value as out of date.

After five unsuccessful retries, the viewer reports `exhausted`. Offer
a button that calls `viewer.retry()`. For `stopped`, inspect `issue`,
correct the cause and replace the viewer. A silent network loss can take
time to detect.

## Clear protected data

Use an HTTPS page, establish the [session and allowed origin](../access-policy.md)
and get the WSS endpoint from trusted application configuration. Replace the
public viewer options with the following pattern.

```js
const viewer = createViewer({
  access: "protected",
  endpoint: trustedWssUrl,
  resources: [{ viewId: "order-summary", entityId: "order-42" }],
  onClear() {
    output.replaceChildren();
  },
});
```

On loss, refusal, timeout or disposal, the client clears its store and
calls `onClear` synchronously before notifying listeners. Also clear hidden
fields, cached copies and charts there. Cancel pending renders so they
cannot restore old data. Protected viewers never retain snapshots or retry
automatically. Dispose before logout, user changes or page hide. Recheck
access before starting another viewer.

## Browser support

Target Chrome and Edge 120+, Firefox 121+, Safari 17+ and iOS/iPadOS 17+.
The example checks cover Chromium, Firefox and WebKit against the service
for this release and ZooGlass 0.1.5. Test your own application on the devices and
browser versions you support.

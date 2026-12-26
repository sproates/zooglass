# Show a live view in a browser

A browser subscribes to a view and receives complete snapshots as it changes.
ZooGlass has already combined the sources and selected the values. The browser's
job is to present the returned data and status, and recover its subscription after
a connection is lost.

## Begin with the subscription baseline

Connect to `/views/live` and send:

```json
{"action":"subscribe","viewId":"order-summary","entityId":"order-42"}
```

Successful admission produces a `subscribed` message with
`recovery: "freshSnapshot"`, followed by a `view-update`. The update contains
`viewId`, `entityId`, `version`, `data`, `provenance`, `publicationSequences` and
`status` alongside `type: "view-update"`.

Wait for that first update before showing the current view. The acknowledgement
alone contains no baseline data. An empty entity has a valid baseline too: it can
have version zero and empty data, or a positive version with empty data. Show its
status so that waiting for required contributions is distinguishable from a
connection that has not yet delivered a snapshot.

For a one-off read, use `GET /views?viewId=…&entityId=…`, encoding both query values.
A known view with no contributions returns an empty snapshot; an unknown view
returns 404. For live display, use the subscription's own baseline rather than
racing a separate HTTP read against incoming updates.

## Run a local browser example

Start with the extracted distribution from the [service walkthrough](getting-started.md).
Create a `viewer` directory beside the service JAR and save this as
`viewer/index.html`. The example needs a modern browser with WebSocket support.
It uses the page's own origin so that no cross-origin exception is required.

```html
<!doctype html>
<html lang="en">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>ZooGlass order view</title>
<style>
  body { max-width: 48rem; margin: 2rem auto; padding: 0 1rem; font: 1rem system-ui; }
  button { font: inherit; padding: .5rem 1rem; }
  pre { overflow: auto; padding: 1rem; background: #f3f3f3; }
</style>
<h1>Order order-42</h1>
<button id="connect" type="button">Connect / reconnect</button>
<p id="connection" role="status">Not connected</p>
<pre id="snapshot">No current snapshot</pre>
<script>
  const connection = document.querySelector('#connection');
  const display = document.querySelector('#snapshot');
  let current;

  function connect() {
    const previous = current;
    current = undefined;
    if (previous) previous.close();
    display.textContent = 'No current snapshot';
    connection.textContent = 'Connecting';
    const endpoint = new URL('/views/live', location.href);
    endpoint.protocol = location.protocol === 'https:' ? 'wss:' : 'ws:';
    const socket = new WebSocket(endpoint);
    current = socket;
    socket.onopen = () => {
      if (current !== socket) return;
      connection.textContent = 'Waiting for snapshot';
      socket.send(JSON.stringify({
        action: 'subscribe', viewId: 'order-summary', entityId: 'order-42'
      }));
    };
    socket.onmessage = event => {
      if (current !== socket) return;
      const message = JSON.parse(event.data);
      if (message.type === 'view-update' &&
          message.viewId === 'order-summary' && message.entityId === 'order-42') {
        display.textContent = JSON.stringify(message, null, 2);
        connection.textContent = 'Live';
      } else if (message.type === 'error') {
        display.textContent = 'No current snapshot';
        connection.textContent = 'Subscription refused; check the request and access';
        socket.close();
      }
    };
    socket.onclose = () => {
      if (current !== socket) return;
      display.textContent = 'No current snapshot';
      connection.textContent = 'Disconnected; reconnect when the service is ready';
    };
    socket.onerror = () => {
      if (current === socket) connection.textContent = 'Connection failed';
    };
  }
  document.querySelector('#connect').onclick = connect;
  connect();
</script>
</html>
```

Stop the previous local service before starting this fresh memory instance:

```sh
java --enable-native-access=ALL-UNNAMED -jar zooglass-{{version}}.jar \
  --server.address=127.0.0.1 --server.port=8080 \
  --zooglass.config="file:$PWD/examples/orders-memory.json" \
  --spring.web.resources.static-locations="file:$PWD/viewer/"
```

Keep the trailing slash on the static directory. In PowerShell use one line and
`$((Get-Location).Path)` instead of `$PWD`. Open `http://127.0.0.1:8080/index.html`.
The browser should show an empty baseline. In another terminal run
`node examples/run-example.mjs orders`. The displayed snapshot should acquire the
order, payment and primary courier's delivery value.

Stop the service and observe the disconnected state. Restart the same memory
example, then press Connect / reconnect. The new empty baseline replaces the old
view, even though its version is lower. Run the Orders client again to repopulate it.
This is a local integration tutorial; the static directory setting does not establish
a protected hosting arrangement for your application.

## Reconnect and replace

Each new subscription starts a new generation with a fresh baseline. Accept that
baseline even if its version is lower than the last value before disconnect, for
example after a memory restart or restoring a backup. Ignore callbacks from an old
socket after its replacement. The example checks socket identity for this reason.

Every `view-update` is complete state, not a JSON patch. Replace the displayed
snapshot instead of merging fields, or removed data could remain visible. A version
gap is not a request to fetch missing messages: live delivery has no replay cursor.
If your application needs an event history, retain it at the source rather than
using view updates as that history.

The example reconnects on a button press. An application can add bounded backoff
with jitter and a visible disconnected state. Avoid an immediate infinite retry
loop, particularly after access refusal or an oversized snapshot. Clear protected
data on access loss and network loss, and obtain a new authorised baseline.

## Handle a slow viewer

The default `disconnectOnOverflow` policy keeps queued updates in FIFO order until
the configured message/byte bound is reached. `coalesceLatestState` instead keeps
the latest waiting update per subscription while preserving opening baselines and
control replies. Neither setting turns the stream into a durable history.

A full queue requests close code 1013. A single oversized message, or an opening
acknowledgement and baseline too large for the entire byte budget, requests 1009.
After 1013, reconnect with backoff and inspect the client's ability to keep up.
After 1009, reduce the view size or increase the configured budget before retrying.
The [configuration reference](../configuration.md) describes delivery bounds.

## Host an application securely

For protected serving, the application establishes the viewer's session and the
policy service decides access to each view/entity. The viewer connects over WSS
from the configured allowed origin. Browser WebSocket clients cannot set an
arbitrary bearer header; use the supported session-cookie arrangement and ensure
your application's cookie scope and browser rules allow it to reach the viewer.

The trusted operator token belongs only to local producer processes. Do not embed
it in the page, put it in a query string or proxy the operator connection to browsers.
Serve untrusted payloads through text nodes or an escaping template system; the
example uses `textContent`, never payload-derived HTML.

Use [protected deployment](../protected-deployment.md) and the
[policy protocol](../access-policy.md) for the exact TLS, origin, cookie and renewal
contracts. In that profile, the viewer listener serves view reads/subscriptions;
host application assets separately under the reviewed application deployment.

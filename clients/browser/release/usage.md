# ZooGlass browser client VERSION

Display a live view from a standalone ZooGlass service. This experimental
client uses native ES modules. It has no runtime dependencies.

## Use the npm package

With the local package file, run `npm install ./zooglass-browser-VERSION.tgz`.
Import the viewer in your browser application. TypeScript declarations are included.

```js
import { createViewer } from "@zooglass/browser";
```

## Use the standalone ZIP

Extract the ZIP into a dedicated web directory. Serve it over HTTP or HTTPS.
Keep both the `browser/` and `node/` directories together. The latter contains
the shared number decoder. No Node.js process is needed to run the page.

The included `index.html` expects the ZooGlass Orders example on the same
origin. For your own page, import from a module script alongside that file.

```js
import { createViewer } from "./browser/zooglass-browser.js";
```

## Show an order

Add `<output id="order"></output>` to your page. After either import, start
a viewer for an order your service exposes publicly.

```js
const output = document.querySelector("#order");
const viewer = createViewer({
  access: "open",
  resources: [{ viewId: "order-summary", entityId: "order-42" }],
});
viewer.subscribe(() => {
  const { connection, resources } = viewer.getState();
  const snapshot = resources[0].current;
  output.textContent = snapshot?.status.publication ?? connection;
});
viewer.start();
```

The viewer connects to `/views/live` on the page host. Replace the displayed
value on every notification, including when the current snapshot disappears.
Call `viewer.dispose()` when removing the screen. Create a new viewer on return.

For restricted data use the protected mode with HTTPS, a trusted WSS endpoint
and a synchronous clearing function. See the
[browser guide](https://github.com/sproates/zooglass/tree/main/clients/browser)
for recovery, access and exact numbers. The repository guide follows development.

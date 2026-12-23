import { createViewer } from "../dist/browser/zooglass-browser.js";

export const order = { viewId: "orders", entityId: "42" };
export const tracking = { viewId: "tracking", entityId: "42" };
export const ack = (pair = order) => ({
  type: "subscribed",
  ...pair,
  recovery: "freshSnapshot",
});
export const update = (version = 0, pair = order) => ({
  type: "view-update",
  ...pair,
  version,
  data: {},
  provenance: {},
  publicationSequences: {},
  status: {
    publication: "waiting",
    missingFields: ["payment"],
    missingRequiredFields: ["payment"],
    fields: {},
    inputs: {},
  },
});

export function setup(t, resources = [order], options = {}) {
  const sockets = [];
  class Socket {
    sent = [];
    closed = false;
    constructor(url) {
      this.url = url;
      sockets.push(this);
    }
    send(raw) {
      this.sent.push(JSON.parse(raw));
    }
    close() {
      this.closed = true;
    }
    receive(message) {
      this.onmessage({ data: JSON.stringify(message) });
    }
  }
  const original = globalThis.WebSocket;
  globalThis.WebSocket = Socket;
  globalThis.location = new URL("https://example.org/orders");
  const viewer = createViewer({ access: "open", resources, ...options });
  t.after(() => {
    viewer.dispose();
    globalThis.WebSocket = original;
    delete globalThis.location;
  });
  function open() {
    viewer.start();
    sockets[0].onopen();
    return sockets[0];
  }
  return { viewer, sockets, open, state: viewer.getState };
}

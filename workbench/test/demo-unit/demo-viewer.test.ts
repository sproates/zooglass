import assert from "node:assert/strict";
import test, { type TestContext } from "node:test";
import { connectDemo } from "../../../demos/shared/viewer.js";
import {
  OrderModel,
  views,
  orderIds,
} from "../../../demos/order-tracker/src/model.js";
import {
  SportsModel,
  views as sportsViews,
  matchIds,
} from "../../../demos/live-sports/src/model.js";

function page(t: TestContext) {
  const button = { hidden: true, onclick: null };
  const doc = Object.assign(new EventTarget(), {
    hidden: false,
    querySelector: () => button,
  });
  const win = new EventTarget();
  const sockets: Socket[] = [];
  class Socket {
    onopen?: () => void;
    onmessage?: (message: { data: string }) => void;
    onclose?: (message: { code: number }) => void;
    sent: { viewId: string; entityId: string }[] = [];
    closed = false;
    constructor() {
      sockets.push(this);
    }
    send(raw: string) {
      this.sent.push(JSON.parse(raw));
    }
    close() {
      this.closed = true;
    }
    baseline(data: unknown = {}, version = 0) {
      const { viewId, entityId } = this.sent.at(-1)!;
      this.onmessage!({
        data: JSON.stringify({
          type: "subscribed",
          viewId,
          entityId,
          recovery: "freshSnapshot",
        }),
      });
      this.update(viewId, entityId, data, version);
    }
    update(viewId: string, entityId: string, data: unknown, version: number) {
      this.onmessage!({
        data: JSON.stringify({
          type: "view-update",
          viewId,
          entityId,
          version,
          data,
          provenance: {},
          publicationSequences: {},
          status: {
            publication: "ready",
            missingFields: [],
            missingRequiredFields: [],
            fields: {},
            inputs: {},
          },
        }),
      });
    }
  }
  for (const [key, value] of Object.entries({
    WebSocket: Socket,
    document: doc,
    window: win,
    location: new URL("http://localhost/"),
  })) {
    const descriptor = Object.getOwnPropertyDescriptor(globalThis, key);
    Object.defineProperty(globalThis, key, { configurable: true, value });
    t.after(() => {
      if (descriptor) Object.defineProperty(globalThis, key, descriptor);
      else Reflect.deleteProperty(globalThis, key);
    });
  }
  return { win, doc, sockets };
}

test("Order observes the first baseline before later updates, and a restored page replaces saved values once", (t) => {
  const { win, doc, sockets } = page(t);
  const model = new OrderModel();
  const events: Record<string, unknown>[] = [];
  doc.addEventListener("order-observation", (e) =>
    events.push((e as CustomEvent).detail),
  );
  const demo = connectDemo({
    name: "order",
    model,
    views,
    ids: orderIds,
    redraw() {},
  });

  const first = sockets[0];
  first.onopen!();
  first.baseline({ order: { cycle: 1 } }, 5);
  first.update("order-summary", "order-1", { order: { cycle: 2 } }, 6);
  for (let i = 1; i < 12; i++) first.baseline();
  assert.equal(model.connected, true);
  const updates = events.filter((event) => event.event === "view-update");
  assert.equal(updates.length, 13);
  assert.deepEqual(updates[0].data, { order: { cycle: 1 } });
  assert.equal(updates[1].version, 6);
  assert.equal(events.filter((e) => e.event === "subscribed").length, 12);
  assert.equal(model.get("order-summary", "order-1")?.version, 6);
  doc.hidden = true;
  doc.dispatchEvent(new Event("visibilitychange"));
  assert.ok(first.closed);
  assert.equal(model.saved("order-summary", "order-1"), true);
  doc.hidden = false;
  doc.dispatchEvent(new Event("visibilitychange"));
  win.dispatchEvent(new Event("pageshow"));
  assert.equal(sockets.length, 2);
  const restored = sockets[1];
  restored.onopen!();
  restored.baseline();
  assert.equal(model.get("order-summary", "order-1")?.version, 0);
  assert.equal(model.saved("order-summary", "order-1"), false);
  assert.equal(model.saved("order-summary", "order-2"), true);
  assert.equal(model.connected, false);
  assert.equal(events.at(-1)?.connectionGeneration, 2);
  demo.close();
  win.dispatchEvent(new Event("pageshow"));
  assert.equal(sockets.length, 2);
});

test("Sports approximates odds only and clears invalid numeric data", (t) => {
  const { sockets } = page(t);
  const model = new SportsModel();
  const demo = connectDemo({
    name: "sports",
    model,
    views: sportsViews,
    ids: matchIds,
    redraw() {},
  });

  const socket = sockets[0];
  socket.onopen!();
  socket.baseline({ market: { odds: { home: 2.1, draw: 3.2, away: 4 } } });
  for (let i = 1; i < 9; i++) socket.baseline();
  assert.deepEqual(model.get("match-market")?.data.market, {
    odds: { home: 2.1, draw: 3.2, away: 4 },
  });
  assert.equal(model.connected, true);
  socket.update("match-market", "match-1", { homeScore: 9007199254740992 }, 1);
  assert.ok(socket.closed);
  assert.equal(model.connected, false);
  assert.equal(model.snapshots.size, 0);
  assert.match(model.connection, /invalid demo data/);
  demo.close();
});

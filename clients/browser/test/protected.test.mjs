import test from "node:test";
import assert from "node:assert/strict";
import { createViewer } from "../dist/browser/zooglass-browser.js";
import { setup, order, ack, update } from "./socket.mjs";

const options = {
  access: "protected",
  endpoint: "wss://viewer.example.org/views/live",
  onClear: () => {},
};

test("require a secure page, explicit WSS endpoint, clearing hook and no retention", (t) => {
  setup(t);
  const create = (overrides) =>
    createViewer({ ...options, resources: [order], ...overrides });
  for (const invalid of [
    { endpoint: undefined },
    { endpoint: "ws://example.org" },
    { onClear: null },
    { retainOnDisconnect: true },
    { access: "open" },
  ]) {
    assert.throws(() => create(invalid), TypeError);
  }
  globalThis.location = new URL("http://example.org");
  assert.throws(() => create({}), TypeError);
});

for (const [issue, lose] of [
  ["transport", (socket) => socket.onerror({})],
  ["policy", (socket) => socket.onclose({ code: 1008 })],
  ["overload", (socket) => socket.onclose({ code: 1013 })],
  [
    "accessDenied",
    (socket) => socket.receive({ type: "error", code: "accessDenied" }),
  ],
  [
    "accessUnavailable",
    (socket) => socket.receive({ type: "error", code: "accessUnavailable" }),
  ],
  ["protocol", (socket) => socket.receive(update())],
]) {
  test(
    "protected " + issue + " clears before notification, never retries",
    (t) => {
      t.mock.timers.enable({ apis: ["setTimeout"] });
      const events = [];
      const { viewer, open, state, sockets } = setup(t, [order], {
        ...options,
        onClear() {
          const entry = state().resources[0];
          events.push([entry.current, entry.saved]);
        },
      });
      const socket = open();
      socket.receive(ack());
      socket.receive(update());
      viewer.subscribe(() => events.push(state().connection));
      const stale = socket.onmessage;
      lose(socket);
      assert.deepEqual(events, ["open", [null, null], "stopped"]);
      assert.equal(state().issue, issue);
      assert.throws(viewer.retry);
      assert.throws(viewer.start);
      stale({ data: JSON.stringify(update(100)) });
      t.mock.timers.tick(60000);
      assert.equal(sockets.length, 1);
      viewer.dispose();
      viewer.dispose();
      assert.deepEqual(events.slice(3), [[null, null], "disposed"]);
    },
  );
}

test("a protected timeout clears with no listeners even if the hook throws", (t) => {
  let now = 0;
  t.mock.method(performance, "now", () => now);
  t.mock.timers.enable({ apis: ["setTimeout"] });
  const log = t.mock.method(console, "error", () => {});
  let clears = 0;
  const { viewer, state } = setup(t, [order], {
    ...options,
    onClear() {
      clears++;
      throw new Error("secret");
    },
  });
  viewer.start();
  now = 10000;
  t.mock.timers.tick(now);
  assert.equal(clears, 1);
  assert.equal(state().issue, "timeout");
  assert.equal(state().connection, "stopped");
  assert.ok(!JSON.stringify(log.mock.calls[0].arguments).includes("secret"));
});

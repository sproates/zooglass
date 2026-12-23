import assert from "node:assert/strict";
import test from "node:test";
import { createViewer } from "../dist/browser/zooglass-browser.js";
import { setup, order, tracking, ack, update } from "./socket.mjs";

test("validate options before opening and copy exact pairs without delimiter collisions", (t) => {
  const first = { viewId: "a:b", entityId: "c" };
  const second = { viewId: "a", entityId: "b:c" };
  const resources = [first, second];
  const { viewer, state, sockets } = setup(t, resources);
  for (const invalid of [
    { access: undefined },
    { access: "protected" },
    { retainOnDisconnect: "true" },
    { resources: [] },
    { resources: [order, { ...order }] },
    {
      resources: Array.from({ length: 33 }, (_, i) => ({
        ...order,
        viewId: String(i),
      })),
    },
    ...[" ", "", "\ud800", "é".repeat(513), null, 1].map((entityId) => ({
      resources: [{ ...order, entityId }],
    })),
    ...[
      "https://example.org",
      "ws://example.org",
      "wss://user@example.org",
      "wss://x/?",
      "wss://x/#frag",
      "wss://x/?token=secret",
    ].map((endpoint) => ({ endpoint })),
  ]) {
    assert.throws(
      () => createViewer({ access: "open", resources, ...invalid }),
      TypeError,
    );
  }
  resources.pop();
  first.viewId = "changed";
  assert.equal(state().resources[0].viewId, "a:b");
  assert.equal(state().resources.length, 2);
  assert.equal(sockets.length, 0);
  viewer.start();
  viewer.start();
  assert.equal(sockets.length, 1);
  assert.equal(sockets[0].url, "wss://example.org/views/live");
});

test("admit 32 pairs and 1024 UTF-8 bytes with a configured endpoint", (t) => {
  const resources = Array.from({ length: 32 }, (_, i) => ({
    viewId: "😀".repeat(256),
    entityId: String(i),
  }));
  const { open, state } = setup(t, resources, {
    endpoint: "wss://example.org/custom",
  });
  const socket = open();
  assert.equal(socket.url, "wss://example.org/custom");
  for (const pair of resources) {
    socket.receive(ack(pair));
    socket.receive(update(0, pair));
  }
  assert.equal(state().pendingCount, 0);
});

test("one pending command, interleaved live updates, complete replacement and stable references", (t) => {
  const { open, viewer, state } = setup(t, [order, tracking]);
  const events = [];
  viewer.subscribe(() => events.push(state()));
  assert.equal(events[0], state());
  const socket = open();
  assert.deepEqual(socket.sent, [{ action: "subscribe", ...order }]);
  socket.receive(ack());
  assert.equal(socket.sent.length, 1);
  socket.receive({ ...update(), data: { total: null } });
  assert.deepEqual(socket.sent[1], { action: "subscribe", ...tracking });
  assert.equal(state().resources[0].current.data.total, null);
  assert.equal(state().pendingCount, 1);
  socket.receive(ack(tracking));
  const waiting = state().resources[1];
  socket.receive(update(9));
  assert.equal(state().resources[1], waiting);
  assert.equal(
    Object.hasOwn(state().resources[0].current.data, "total"),
    false,
  );
  const changed = update(10);
  changed.status.publication = "partial";
  changed.status.missingRequiredFields = [];
  socket.receive(changed);
  const first = state().resources[0];
  assert.equal(first.current.status.publication, "partial");
  socket.receive(update(0, tracking));
  assert.equal(state().resources[0], first);
  assert.equal(state().pendingCount, 0);
  assert.deepEqual(
    events.map((s) => s.resources.map((r) => r.phase).join("/")),
    [
      "pending/pending",
      "pending/pending",
      "awaitingAck/pending",
      "awaitingBaseline/pending",
      "current/pending",
      "current/awaitingAck",
      "current/awaitingBaseline",
      "current/awaitingBaseline",
      "current/awaitingBaseline",
      "current/current",
    ],
  );
  for (const item of [
    state(),
    state().resources,
    first,
    first.current,
    first.current.status.missingFields,
  ]) {
    assert.ok(Object.isFrozen(item));
  }
  const late = socket.onmessage;
  socket.onclose({ code: 1008 });
  assert.equal(state().issue, "policy");
  assert.ok(
    state().resources.every(
      (entry) => entry.phase === "cleared" && !entry.current && !entry.saved,
    ),
  );
  assert.equal(state().pendingCount, 2);
  const stopped = state();
  late({ data: JSON.stringify(update(11)) });
  assert.equal(state(), stopped);
  assert.throws(viewer.start);
});

test("disposal from baseline notification wins over further requests and stale callbacks", (t) => {
  const { open, state, viewer } = setup(t, [order, tracking]);
  viewer.subscribe(() => {
    if (state().resources[0].current) {
      viewer.dispose();
    }
  });
  const seen = [];
  viewer.subscribe(() => seen.push(state().connection));
  const socket = open();
  const late = socket.onclose;
  socket.receive(ack());
  socket.receive(update());
  late({ code: 1013 });
  viewer.dispose();
  assert.deepEqual(seen, ["idle", "connecting", "open", "open", "disposed"]);
  assert.equal(socket.sent.length, 1);
  assert.ok(socket.closed);
  assert.throws(viewer.start);
  assert.throws(() => viewer.subscribe(() => {}));
});

test("isolate listener failures, skip removed registrations and dispose before opening", (t) => {
  const { viewer, sockets, state } = setup(t);
  const report = t.mock.method(console, "error", () => {});
  const remove = viewer.subscribe(() => {
    throw new Error("private data");
  });
  let calls = 0;
  let unsubscribe;
  viewer.subscribe(() => {
    if (state().connection === "connecting") {
      unsubscribe();
      unsubscribe();
      viewer.dispose();
    }
  });
  unsubscribe = viewer.subscribe(() => calls++);
  viewer.start();
  remove();
  assert.equal(report.mock.callCount(), 3);
  assert.ok(
    report.mock.calls.every(
      (call) => !JSON.stringify(call.arguments).includes("private data"),
    ),
  );
  assert.equal(calls, 1);
  assert.equal(sockets.length, 0);
});

for (const [label, messages] of [
  ["early baseline", [update()]],
  ["wrong pair", [ack(tracking)]],
  ["unsupported recovery", [{ ...ack(), recovery: "replay" }]],
  ["repeated acknowledgement", [ack(), ack()]],
  ["unknown update", [ack(), update(0, tracking)]],
  ["repeated version", [ack(), update(2), update(2)]],
  ["regression", [ack(), update(2), update(1)]],
]) {
  test(label + " stops the group", (t) => {
    const { open, state } = setup(t);
    const socket = open();
    for (const message of messages) {
      socket.receive(message);
    }
    assert.equal(state().issue, "protocol");
    assert.equal(state().resources[0].current, null);
    assert.ok(socket.closed);
  });
}

for (const [issue, event] of [
  ["request", (s) => s.receive({ type: "error", message: "private" })],
  ["accessDenied", (s) => s.receive({ type: "error", code: "accessDenied" })],
  [
    "accessUnavailable",
    (s) => s.receive({ type: "error", code: "accessUnavailable" }),
  ],
  ["size", (s) => s.onclose({ code: 1009 })],
  ["overload", (s) => s.onclose({ code: 1013 })],
  ["transport", (s) => s.onerror({})],
]) {
  test(issue + " clears all pairs without server diagnostics", (t) => {
    const { open, state } = setup(t, [order, tracking]);
    const socket = open();
    socket.receive(ack());
    socket.receive(update());
    event(socket);
    assert.equal(state().issue, issue);
    assert.equal(state().pendingCount, 2);
    assert.ok(!JSON.stringify(state()).includes("private"));
  });
}

test("a late acknowledgement does not extend the baseline deadline", (t) => {
  let now = 0;
  t.mock.method(performance, "now", () => now);
  const { open, state } = setup(t);
  const socket = open();
  now = 9999;
  socket.receive(ack());
  now = 10000;
  socket.receive(update());
  assert.equal(state().issue, "timeout");
});

test("the total startup deadline still applies across successful pairs", (t) => {
  let now = 0;
  t.mock.method(performance, "now", () => now);
  const pairs = [order, tracking, { viewId: "eta", entityId: "42" }];
  const { viewer, sockets, state } = setup(t, pairs);
  viewer.start();
  now = 9000;
  const socket = sockets[0];
  socket.onopen();
  for (const pair of pairs.slice(0, 2)) {
    now += 9000;
    socket.receive(ack(pair));
    socket.receive(update(0, pair));
  }
  assert.equal(state().pendingCount, 1);
  now = 30000;
  socket.receive(ack(pairs[2]));
  assert.equal(state().issue, "timeout");
  assert.equal(state().pendingCount, 3);
});

test("a missing handshake times out even without socket callbacks", (t) => {
  let now = 0;
  t.mock.method(performance, "now", () => now);
  t.mock.timers.enable({ apis: ["setTimeout"] });
  const { viewer, state, sockets } = setup(t);
  viewer.start();
  now = 10000;
  t.mock.timers.tick(now);
  assert.equal(state().issue, "timeout");
  assert.ok(sockets[0].closed);
});

test("a blocked socket constructor interrupts the viewer without leaking the error", (t) => {
  const { viewer, state } = setup(t);
  globalThis.WebSocket = class {
    constructor() {
      throw new Error("private");
    }
  };
  viewer.start();
  assert.equal(state().issue, "transport");
  assert.equal(state().connection, "recovering");
  assert.ok(!JSON.stringify(state()).includes("private"));
});

test("a failed second send clears the first baseline", (t) => {
  const { open, state } = setup(t, [order, tracking]);
  const socket = open();
  socket.receive(ack());
  socket.send = () => {
    throw new Error("closed");
  };
  socket.receive(update());
  assert.equal(state().issue, "transport");
  assert.equal(state().pendingCount, 2);
  assert.ok(socket.closed);
});

import assert from "node:assert/strict";
import test from "node:test";
import { setup, order, tracking, ack, update } from "./socket.mjs";

function clock(t) {
  let now = 0;
  t.mock.method(performance, "now", () => now);
  t.mock.timers.enable({ apis: ["setTimeout"] });
  return (ms, suspended = false) => {
    now += ms;
    if (!suspended) {
      t.mock.timers.tick(ms);
    }
  };
}

function baseline(socket, version = 0, pair = order) {
  socket.receive(ack(pair));
  socket.receive(update(version, pair));
}

test("recover each pair from a new baseline while keeping saved snapshots separate", (t) => {
  const tick = clock(t);
  const { open, sockets, state } = setup(t, [order, tracking], {
    retainOnDisconnect: true,
  });
  const first = open();
  baseline(first, 31);
  baseline(first, 17, tracking);
  const previous = state().resources.map((r) => r.current);
  const staleMessage = first.onmessage;
  const staleClose = first.onclose;
  tick(60000);
  first.onclose({ code: 1013 });
  assert.equal(state().connection, "recovering");
  assert.equal(state().pendingCount, 2);
  assert.ok(
    state().resources.every((r, i) => !r.current && r.saved === previous[i]),
  );
  tick(250);
  const second = sockets[1];
  second.onopen();
  assert.deepEqual(second.sent, [{ action: "subscribe", ...order }]);
  assert.equal(state().issue, null);
  baseline(second, 0);
  const [a, b] = state().resources;
  assert.equal(a.current.version, 0n);
  assert.equal(a.saved, null);
  assert.equal(b.saved, previous[1]);
  second.onclose({ code: 1006 });
  tick(499);
  assert.equal(sockets.length, 2);
  tick(1);
  const third = sockets[2];
  assert.equal(state().resources[0].saved, a.current);
  assert.equal(state().resources[1].saved, b.saved);
  third.onopen();
  baseline(third, 0);
  baseline(third, 17, tracking);
  const stable = state();
  staleMessage({ data: JSON.stringify(update(99)) });
  staleClose({ code: 1008 });
  assert.equal(state(), stable);
  assert.ok(state().resources.every((r) => !r.saved));
  third.onclose({ code: 1006 });
  tick(250);
  assert.equal(sockets.length, 4);
  sockets[3].onclose({ code: 1009 });
  assert.equal(state().connection, "stopped");
  assert.ok(state().resources.every((r) => !r.saved && !r.current));
});

test("five additional attempts then a fresh budget only by explicit retry", (t) => {
  const tick = clock(t);
  const { viewer, open, state, sockets } = setup(t, [order], {
    retainOnDisconnect: true,
  });
  assert.throws(viewer.retry);
  const first = open();
  baseline(first, 3);
  for (const delay of [250, 500, 1000, 2000, 2000]) {
    const n = sockets.length;
    sockets.at(-1).onclose({ code: 1006 });
    assert.throws(viewer.retry);
    viewer.start();
    tick(delay - 1);
    assert.equal(sockets.length, n);
    tick(1);
    assert.equal(sockets.length, n + 1);
  }
  sockets.at(-1).onclose({ code: 1013 });
  assert.equal(state().connection, "exhausted");
  assert.equal(state().resources[0].saved.version, 3n);
  assert.throws(viewer.start);
  tick(60000);
  assert.equal(sockets.length, 6);
  viewer.retry();
  assert.equal(sockets.length, 7);
  assert.throws(viewer.retry);
  sockets.at(-1).onopen();
  baseline(sockets.at(-1), 1);
  assert.equal(state().resources[0].current.version, 1n);
  assert.equal(state().resources[0].saved, null);
});

test("the total budget covers handshakes and backoff and wins after suspension", (t) => {
  const tick = clock(t);
  const { viewer, state, sockets } = setup(t);
  viewer.start();
  tick(10000);
  assert.equal(state().issue, "timeout");
  tick(250);
  tick(10000);
  tick(500);
  assert.equal(sockets.length, 3);
  tick(9250, true);
  sockets.at(-1).onopen();
  assert.equal(state().connection, "exhausted");
  viewer.retry();
  sockets.at(-1).onclose({ code: 1006 });
  tick(31000, true);
  tick(250);
  assert.equal(state().connection, "exhausted");
  assert.equal(sockets.length, 4);
});

for (const [code, issue] of [
  [1008, "policy"],
  [1009, "size"],
  [1013, "overload"],
  [1006, "transport"],
]) {
  test(
    "generic error retires updates before classification of " + code,
    (t) => {
      const tick = clock(t);
      const { open, state, sockets } = setup(t);
      const socket = open();
      baseline(socket);
      const late = socket.onmessage;
      socket.onerror({});
      const close = socket.onclose;
      assert.equal(state().pendingCount, 1);
      assert.equal(state().resources[0].saved, null);
      late({ data: JSON.stringify(update(1)) });
      tick(999);
      assert.equal(sockets.length, 1);
      close({ code });
      close({ code: 1008 });
      assert.equal(state().issue, issue);
      tick(250);
      assert.equal(sockets.length, code === 1008 || code === 1009 ? 1 : 2);
    },
  );
}

test("a missing close gets one second and a late classification cannot retire the replacement", (t) => {
  const tick = clock(t);
  const { open, sockets, state } = setup(t);
  const first = open();
  first.onerror({});
  const late = first.onclose;
  tick(1000);
  tick(250);
  late({ code: 1008 });
  assert.equal(sockets.length, 2);
  assert.equal(state().connection, "connecting");
});

for (const wait of [true, false]) {
  test(
    "dispose cancels " + (wait ? "close classification" : "backoff"),
    (t) => {
      const tick = clock(t);
      const { open, sockets, viewer, state } = setup(t);
      const first = open();
      if (wait) {
        first.onerror({});
      } else {
        first.onclose({ code: 1006 });
      }
      const stale = first.onclose;
      viewer.dispose();
      stale?.({ code: 1013 });
      tick(60000);
      assert.equal(sockets.length, 1);
      assert.equal(state().connection, "disposed");
      assert.throws(viewer.retry);
    },
  );
}

test("saved slots still count towards the group's capacity after recovery", (t) => {
  const tick = clock(t);
  const pairs = Array.from({ length: 9 }, (_, i) => ({
    ...order,
    entityId: String(i),
  }));
  const { open, state, sockets } = setup(t, pairs, {
    retainOnDisconnect: true,
  });
  const first = open();
  baseline(first, 0, pairs[0]);
  for (const pair of pairs.slice(1)) {
    first.receive(ack(pair));
    first.onmessage({
      data: JSON.stringify(update(0, pair)).padEnd(1024 * 1024 - 128),
    });
  }
  first.onclose({ code: 1006 });
  tick(250);
  const second = sockets[1];
  second.onopen();
  second.receive(ack(pairs[0]));
  second.onmessage({ data: JSON.stringify(update(0, pairs[0])).padEnd(2048) });
  assert.equal(state().issue, "capacity");
  assert.ok(state().resources.every((r) => !r.saved && !r.current));
});

test("a queued timer cannot reopen a disposed viewer or expire a completed handshake", (t) => {
  let now = 0;
  t.mock.method(performance, "now", () => now);
  const queued = [];
  t.mock.method(globalThis, "setTimeout", (callback) => queued.push(callback));
  t.mock.method(globalThis, "clearTimeout", () => {});
  const { open, state, sockets, viewer } = setup(t);
  const socket = open();
  baseline(socket);
  now = 20000;
  for (const callback of queued.splice(0)) {
    callback();
  }
  assert.equal(state().connection, "open");
  socket.onclose({ code: 1006 });
  assert.equal(queued.length, 1);
  viewer.dispose();
  now += 250;
  queued[0]();
  assert.equal(sockets.length, 1);
  assert.equal(state().connection, "disposed");
});

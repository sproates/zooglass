import assert from "node:assert/strict";
import { IncomingMessage } from "node:http";
import { Socket } from "node:net";
import test from "node:test";
import { restartRoute } from "../../src/demos/orders/restart-route.js";

function request(gate: ReturnType<typeof restartRoute>) {
  const socket = new Socket();
  gate.upgrade(new IncomingMessage(socket), socket, Buffer.alloc(0));
  return socket;
}

test("a slow planned restart admits waiting browsers once while dropping abandoned upgrades", (t) => {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  const signal = new AbortController();
  const gate = restartRoute(signal.signal);
  const first = request(gate);
  const retired = request(gate);
  retired.destroy();
  t.mock.timers.tick(7700);
  const received: unknown[] = [];
  gate.finish({ upgrade: (_, socket) => received.push(socket) });
  gate.finish();
  signal.abort();
  assert.deepEqual(received, [first]);
  assert.equal(first.destroyed, false);
  first.destroy();
});

test("restart handshakes are bounded by count, duration and run lifetime", (t) => {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  const controller = new AbortController();
  const gate = restartRoute(controller.signal);
  const pending = Array.from({ length: 16 }, () => request(gate));
  assert.equal(request(gate).destroyed, true);
  t.mock.timers.tick(8000);
  assert.ok(pending.every((socket) => socket.destroyed));
  const late = request(gate);
  assert.equal(late.destroyed, false);
  controller.abort();
  assert.ok(late.destroyed);
  gate.finish({
    upgrade: () => assert.fail("retired viewer reached another run"),
  });
  assert.ok(request(gate).destroyed);
});

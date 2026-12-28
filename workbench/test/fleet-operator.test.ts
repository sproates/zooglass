import assert from "node:assert/strict";
import { on, once } from "node:events";
import test, { type TestContext } from "node:test";
import { WebSocket, WebSocketServer } from "ws";
import { runDemo } from "../src/cli/demo.js";
import { loadCars } from "../src/demos/vehicle/continuous/journeys.js";
import { operatorHost } from "../src/demos/vehicle/operator/host.js";
import { fleetReporting } from "../src/demos/vehicle/operator/reporting.js";
import {
  runFleet,
  startOperatorSession,
} from "../src/demos/vehicle/operator/session.js";

const limits = { timeout: 15000 };
function open(
  origin: string,
  path = "/operator",
  options: WebSocket.ClientOptions = {},
) {
  return new WebSocket(origin.replace("http:", "ws:") + path, {
    origin,
    ...options,
  });
}
async function tab(t: TestContext, origin: string, path?: string) {
  const socket = open(origin, path);
  t.after(() => {
    socket.terminate();
  });
  const messages = on(socket, "message", {
    signal: t.signal,
    close: ["close"],
  });
  await once(socket, "open", { signal: t.signal });
  return {
    socket,
    async next() {
      const message = await messages.next();
      assert.ok(!message.done, "connection closed before expected message");
      return JSON.parse(String(message.value[0]));
    },
  };
}
async function fixture(t: TestContext) {
  const fleet = fleetReporting(await loadCars(), async () => {});
  await fleet.step();
  const host = await operatorHost(fleet, "http://127.0.0.1", t.signal);
  t.after(() => host.close());
  return { fleet, host, origin: host.origin };
}

test("operator launch rejects aliases, mixed modes and all network bindings", async () => {
  for (const extra of [
    "--bind=127.0.0.1",
    "--bind=10.0.0.1",
    "--continuous",
    "--interactive",
    "--operator",
    "--auto",
    "--fleet",
  ]) {
    await assert.rejects(
      runDemo(["vehicle-tracker", extra, "--operator"]),
      /Usage:.*--operator/,
    );
  }
});

test(
  "two tabs share one reservation and reconnect without replaying it",
  limits,
  async (t) => {
    const { fleet, host, origin } = await fixture(t);
    const a = await tab(t, origin);
    const b = await tab(t, origin);
    const initial = await a.next();
    assert.deepEqual(await b.next(), initial);
    assert.equal(initial.revision, 0);
    assert.equal(initial.ready, true);
    assert.equal(initial.feeds.length, 6);
    const request = {
      runId: initial.runId,
      revision: 0,
      kind: "set",
      carId: "car-2",
      interval: 6,
    };
    for (const client of [a, b]) {
      client.socket.send(JSON.stringify(request));
    }
    const pending = await a.next();
    assert.deepEqual(await b.next(), pending);
    assert.equal(pending.revision, 1);
    assert.equal(pending.effectiveTick, 1);
    assert.equal(pending.feeds[1].interval, 1);
    assert.deepEqual(pending.pending, {
      kind: "set",
      carId: "car-2",
      interval: 6,
    });
    const rejection = await Promise.race([a.next(), b.next()]);
    assert.deepEqual(rejection, { ...pending, rejected: "stale" });
    a.socket.terminate();
    b.socket.terminate();
    const c = await tab(t, origin);
    assert.deepEqual(await c.next(), pending);
    c.socket.send(JSON.stringify({ ...request, revision: 1 }));
    assert.equal((await c.next()).rejected, "busy");
    await fleet.step();
    host.changed();
    const active = await c.next();
    assert.equal(active.pending, undefined);
    assert.equal(active.feeds[1].interval, 6);
    c.socket.send(JSON.stringify({ ...request, revision: 1, runId: "other" }));
    assert.equal((await c.next()).rejected, "stale");
    c.socket.send(
      JSON.stringify({
        kind: "delay",
        carId: "car-2",
        runId: initial.runId,
        revision: 1,
      }),
    );
    assert.equal((await c.next()).rejected, "requires-every-tick");
    c.socket.send(
      JSON.stringify({ kind: "restore", runId: initial.runId, revision: 1 }),
    );
    assert.equal((await c.next()).revision, 2);
    await fleet.step();
    host.changed();
    assert.equal((await c.next()).feeds[1].interval, 1);
  },
);

test(
  "rejects unknown fields, duplicate keys, malformed input and wrong values without reserving a revision",
  limits,
  async (t) => {
    const { origin } = await fixture(t);
    const client = await tab(t, origin);
    const snapshot = await client.next();
    const command = {
      runId: snapshot.runId,
      revision: 0,
      kind: "set",
      carId: "car-1",
      interval: 6,
    };
    for (const invalid of [
      "{",
      "null",
      "[]",
      JSON.stringify({ ...command, extra: 1 }),
      JSON.stringify({ ...command, kind: "start" }),
      JSON.stringify({ ...command, interval: 2 }),
      JSON.stringify({ ...command, interval: "6" }),
      JSON.stringify(command).replace(
        '"interval":6',
        '"interval":1,"interval":6',
      ),
      JSON.stringify(command).replace(
        '"interval":6',
        '"interval":6.00000000000000001',
      ),
    ]) {
      client.socket.send(invalid);
      assert.deepEqual(await client.next(), {
        ...snapshot,
        rejected: "invalid",
      });
    }
    client.socket.send(JSON.stringify({ ...command, carId: "missing" }));
    assert.deepEqual(await client.next(), {
      ...snapshot,
      rejected: "unknown-car",
    });
    for (const frame of [Buffer.from("{}"), "x".repeat(1025)]) {
      const peer = await tab(t, origin);
      await peer.next();
      const closed = once(peer.socket, "close");
      peer.socket.send(frame);
      await closed;
    }
  },
);

test(
  "only the exact local host, origin and path can open bounded controls",
  limits,
  async (t) => {
    const { origin } = await fixture(t);
    assert.equal(new URL(origin).hostname, "127.0.0.1");
    await Promise.all(
      [
        open(origin, "/operator?query"),
        open(origin, "/operator", { origin: "https://example.org" }),
        open(origin, "/operator", { origin: undefined }),
        open(origin, "/operator", { headers: { Host: "localhost" } }),
      ].map((socket) => assert.rejects(once(socket, "open"), /403/)),
    );
    for (let i = 0; i < 8; i++) {
      const peer = await tab(t, origin);
      await peer.next();
    }
    await assert.rejects(once(open(origin), "open"), /503/);
  },
);

test(
  "a rejected publication stops the operator, closes all sources and releases the host",
  limits,
  async (t) => {
    const server = new WebSocketServer({ host: "127.0.0.1", port: 0 });
    t.after(async () => {
      for (const client of server.clients) {
        client.terminate();
      }
      await new Promise<void>((resolve) => server.close(() => resolve()));
    });
    await once(server, "listening");
    const address = server.address();
    assert.ok(address && typeof address !== "string");
    const closures: Promise<unknown>[] = [];
    server.on("connection", (peer) => {
      closures.push(once(peer, "close"));
      peer.on("message", (data) => {
        const { sourceId, epoch, sourceEntityId, publicationSequence } =
          JSON.parse(String(data));
        peer.send(
          JSON.stringify({
            stream: { sourceId, epoch, sourceEntityId },
            publicationSequence,
            status: publicationSequence === 1 ? "applied" : "rejected",
            reason: "fixture",
          }),
        );
      });
    });
    let closed = 0;
    const session = await runFleet({
      baseUrl: "http://127.0.0.1:" + address.port,
      signal: t.signal,
      async close() {
        closed++;
      },
    });
    const failure = assert.rejects(session.done, /rejected.*fixture/);
    const client = await tab(t, session.origin);
    await Promise.all([once(client.socket, "close"), failure, ...closures]);
    assert.equal(closed, 1);
    assert.equal(closures.length, 6);
    await assert.rejects(fetch(session.origin));
  },
);

test(
  "operator session exposes real live positions, accepts silence and shuts down both routes",
  { timeout: 45000 },
  async (t) => {
    const stop = new AbortController();
    const session = await startOperatorSession(
      AbortSignal.any([t.signal, stop.signal]),
    );
    const done = assert.rejects(session.done, { name: "AbortError" });
    t.after(async () => {
      stop.abort();
      await done;
    });
    const controls = await tab(t, session.origin);
    const initial = await controls.next();
    await assert.rejects(
      once(open(session.origin, "/views/live/other-run"), "open"),
      /403/,
    );
    const data = await tab(t, session.origin, "/views/live/" + initial.runId);
    const carId = "car-1";
    data.socket.send(
      JSON.stringify({
        action: "subscribe",
        viewId: "fleet-3s",
        entityId: carId,
      }),
    );
    assert.equal((await data.next()).type, "subscribed");
    const first = await data.next();
    assert.equal(first.type, "view-update");
    assert.ok(first.data.position.sequence >= 1);
    controls.socket.send(
      JSON.stringify({
        runId: initial.runId,
        revision: 0,
        kind: "set",
        carId,
        interval: "silent",
      }),
    );
    let state = await controls.next();
    while (state.revision === 0) {
      state = await controls.next();
    }
    assert.equal(state.pending.interval, "silent");
    assert.equal((await controls.next()).feeds[0].interval, "silent");
    let last = await data.next();
    while (last.status.fields.position.freshness !== "stale") {
      last = await data.next();
    }
    assert.ok(last.data.position.sequence >= first.data.position.sequence);
    const closed = [once(controls.socket, "close"), once(data.socket, "close")];
    stop.abort();
    await Promise.all([done, ...closed]);
    await assert.rejects(fetch(session.origin));
  },
);

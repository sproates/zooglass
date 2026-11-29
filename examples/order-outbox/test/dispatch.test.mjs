import assert from "node:assert/strict";
import test from "node:test";
import { once } from "node:events";
import { createServer } from "node:http";
import { copyFile } from "node:fs/promises";
import { join } from "node:path";
import { WebSocketServer } from "ws";
import { OrderStore } from "../src/store.mjs";
import { dispatchOnce } from "../src/dispatch.mjs";
import { fixture, first, inspectDatabase } from "./support.mjs";
const bearer = "fixture-operator-token-at-least-32-characters";
function receipt(event, patch = {}) {
  return JSON.stringify({
    status: "committed",
    reason: "sqlite",
    stream: {
      sourceId: event.sourceId,
      epoch: event.epoch,
      sourceEntityId: event.sourceEntityId,
    },
    publicationSequence: event.publicationSequence,
    version: event.publicationSequence,
    changedViews: ["orders"],
    targets: [
      {
        viewId: "orders",
        entityId: event.sourceEntityId,
        status: "accepted",
        reason: null,
        changedFields: ["status"],
        fields: [
          { field: "status", status: "accepted", reason: null, changed: true },
        ],
      },
    ],
    ...patch,
  });
}
async function server(t, receive) {
  const http = createServer();
  const ws = new WebSocketServer({ server: http });
  const frames = [];
  ws.on("connection", (peer) => {
    peer.on("error", () => {});
    peer.on("message", (bytes) => {
      frames.push(bytes.toString());
      receive(peer, JSON.parse(bytes.toString()), frames.length);
    });
  });
  http.listen(0, "127.0.0.1");
  await once(http, "listening");
  t.after(async () => {
    for (const peer of ws.clients) peer.terminate();
    await new Promise((r) => ws.close(r));
    await new Promise((r) => http.close(r));
  });
  return { origin: `http://127.0.0.1:${http.address().port}`, frames };
}
test("held episode persists across poll/restart and blocks later rows until explicit same-byte retry", async (t) => {
  let recover = false;
  const transport = await server(t, (ws, event) =>
    recover
      ? ws.send(
          receipt(event, {
            status: "duplicate",
            reason: "alreadyCommitted",
            changedViews: [],
          }),
        )
      : ws.terminate(),
  );
  const f = await fixture(t, { origin: transport.origin, maxAttempts: 1 });
  let store = new OrderStore(f.path, f.config);
  store.apply(first);
  store.apply({ ...first, commandId: "c2", status: "paid" });
  assert.deepEqual(await dispatchOnce(store, bearer), { kind: "paused" });
  assert.equal(transport.frames.length, 0);
  store.resume("history-1");
  assert.deepEqual(await dispatchOnce(store, bearer), { kind: "held", id: 1 });
  assert.deepEqual(await dispatchOnce(store, bearer), { kind: "held", id: 1 });
  store.close();
  store = new OrderStore(f.path, f.config);
  store.resume("history-1");
  assert.deepEqual(await dispatchOnce(store, bearer), { kind: "held", id: 1 });
  assert.equal(transport.frames.length, 1);
  assert.throws(() => store.retry(2), /oldest/);
  const original = store.inspect().outbox[0].bytes;
  recover = true;
  store.retry(1);
  assert.deepEqual(await dispatchOnce(store, bearer), {
    kind: "delivered",
    id: 1,
  });
  assert.deepEqual(transport.frames, [original, original]);
  store.close();
  const saved = inspectDatabase(f.path);
  assert.equal(saved.outbox[0].state, "delivered");
  assert.equal(saved.outbox[1].state, "pending");
  assert.equal(saved.outbox[0].retries, 1);
  assert.equal(saved.orders[0].status, "paid");
});
for (const patch of [
  { status: "applied", reason: "memory" },
  { status: "duplicate", reason: "alreadyApplied", changedViews: [] },
  {
    status: "duplicate",
    reason: "alreadyCommitted",
    targets: null,
    changedViews: [],
  },
  {
    status: "rejected",
    reason: "outsideRetention",
    targets: [],
    changedViews: [],
  },
])
  test(`non-durable or unresolved policy ${JSON.stringify(patch)} stays blocked`, async (t) => {
    const transport = await server(t, (ws, event) =>
      ws.send(receipt(event, patch)),
    );
    const f = await fixture(t, { origin: transport.origin });
    const store = new OrderStore(f.path, f.config);
    store.apply(first);
    store.resume("history-1");
    assert.deepEqual(await dispatchOnce(store, bearer), {
      kind: "blocked",
      id: 1,
    });
    assert.deepEqual(await dispatchOnce(store, bearer), {
      kind: "blocked",
      id: 1,
    });
    assert.equal(transport.frames.length, 1);
    assert.ok(store.inspect().outbox[0].receipt);
    store.close();
  });
test("accepted durable admission with rejected required target is blocked", async (t) => {
  const transport = await server(t, (ws, event) =>
    ws.send(
      receipt(event, {
        changedViews: [],
        targets: [
          {
            viewId: "orders",
            entityId: null,
            status: "rejected",
            reason: "unknownEntityMapping",
            changedFields: [],
            fields: [],
          },
        ],
      }),
    ),
  );
  const f = await fixture(t, { origin: transport.origin });
  const store = new OrderStore(f.path, f.config);
  store.apply(first);
  store.resume("history-1");
  assert.equal((await dispatchOnce(store, bearer)).kind, "blocked");
  store.close();
});
test("active delivery keeps ownership and prohibits close, pause, business mutation and second dispatch", async (t) => {
  let received;
  const barrier = new Promise((r) => (received = r));
  let peer, event;
  const transport = await server(t, (ws, value) => {
    peer = ws;
    event = value;
    received();
  });
  const f = await fixture(t, { origin: transport.origin });
  const store = new OrderStore(f.path, f.config);
  store.apply(first);
  store.resume("history-1");
  const delivery = dispatchOnce(store, bearer);
  await barrier;
  assert.throws(() => store.close(), /active/);
  assert.throws(() => store.pause(), /active/);
  assert.throws(() => store.apply({ ...first, commandId: "c2" }), /active/);
  await assert.rejects(dispatchOnce(store, bearer), /active/);
  assert.throws(
    () => new OrderStore(f.path, f.config),
    (e) => e.code === "SQLITE_BUSY",
  );
  peer.send(receipt(event));
  assert.equal((await delivery).kind, "delivered");
  store.pause();
  store.close();
});
test("cancellation persists a hold and cannot create an implicit new episode", async (t) => {
  const controller = new AbortController();
  const transport = await server(t, () => controller.abort());
  const f = await fixture(t, { origin: transport.origin });
  const store = new OrderStore(f.path, f.config);
  store.apply(first);
  store.resume("history-1");
  assert.equal(
    (await dispatchOnce(store, bearer, controller.signal)).kind,
    "held",
  );
  const evidence = JSON.parse(store.inspect().outbox[0].diagnostic);
  assert.equal(evidence.reason, "aborted");
  assert.equal(evidence.mayHaveSent, true);
  store.close();
  const next = new OrderStore(f.path, f.config);
  assert.equal((await dispatchOnce(next, bearer)).kind, "held");
  assert.equal(transport.frames.length, 1);
  next.close();
});
test("managed restore is externally quiesced and pause is re-established on the restored app store", async (t) => {
  const transport = await server(t, () =>
    assert.fail("paused restore must not send"),
  );
  const f = await fixture(t, { origin: transport.origin });
  let store = new OrderStore(f.path, f.config);
  store.apply(first);
  store.resume("history-1");
  store.close();
  const backup = join(f.directory, "backup.db");
  await copyFile(f.path, backup);
  store = new OrderStore(f.path, f.config);
  store.pause();
  store.close();
  // Both stores would be replaced only while all dispatch processes are stopped.
  await copyFile(backup, f.path);
  store = new OrderStore(f.path, f.config);
  assert.equal(store.inspect().paused, false);
  store.pause();
  assert.equal((await dispatchOnce(store, bearer)).kind, "paused");
  assert.equal(transport.frames.length, 0);
  store.close();
});

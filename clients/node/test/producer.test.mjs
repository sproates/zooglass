import test from "node:test";
import assert from "node:assert/strict";
import { once } from "node:events";
import { createServer } from "node:http";
import { WebSocketServer } from "ws";
import { createProducer, preparePublication } from "../dist/index.js";
const raw =
  ' {"sourceId":"feed","epoch":"run","sourceEntityId":"item","publicationSequence":1,"type":"reading","payload":{"v":9007199254740993}} ';
const publication = preparePublication(raw);
const response = (patch = {}) =>
  JSON.stringify({
    status: "committed",
    reason: "sqlite",
    stream: { sourceId: "feed", epoch: "run", sourceEntityId: "item" },
    publicationSequence: 1,
    version: 1,
    changedViews: [],
    targets: [],
    ...patch,
  });
async function fixture(t, handle, options = {}) {
  const server = createServer();
  const wss = new WebSocketServer({ server, ...options });
  const received = [];
  wss.on("connection", (ws, request) => {
    ws.on("error", () => {});
    ws.on("message", (bytes) => {
      received.push(bytes.toString());
      handle(ws, request, received.length);
    });
  });
  server.listen(0, "127.0.0.1");
  await once(server, "listening");
  t.after(async () => {
    for (const ws of wss.clients) ws.terminate();
    await new Promise((r) => wss.close(r));
    await new Promise((r) => server.close(r));
  });
  return {
    origin: `http://127.0.0.1:${server.address().port}`,
    bearer: "fixture-operator-token-at-least-32-characters",
    received,
  };
}
function producer(t, settings) {
  const p = createProducer(settings);
  t.after(() => p.close());
  return p;
}
test("lost receipt retries exact bytes, authenticates without browser Origin, then accepts duplicate", async (t) => {
  const f = await fixture(t, (ws, request, n) => {
    assert.equal(request.url, "/events");
    assert.equal(
      request.headers.authorization,
      "Bearer fixture-operator-token-at-least-32-characters",
    );
    assert.equal(request.headers.origin, undefined);
    if (n === 1) ws.terminate();
    else ws.send(response({ status: "duplicate", reason: "alreadyCommitted" }));
  });
  const result = await producer(t, f).deliver(publication);
  assert.equal(result.kind, "receipt");
  assert.equal(result.attempts, 2);
  assert.equal(result.receipt.durable, true);
  assert.deepEqual(f.received, [raw, raw]);
});
test("processing failure retries finitely and retains diagnostic evidence", async (t) => {
  const f = await fixture(t, (ws) =>
    ws.send(
      response({
        status: "failed",
        reason: "processingFailure",
        version: null,
      }),
    ),
  );
  const result = await producer(t, { ...f, maxAttempts: 2 }).deliver(
    publication,
  );
  assert.equal(result.kind, "unresolved");
  assert.equal(result.reason, "processingFailure");
  assert.equal(result.attempts, 2);
  assert.equal(result.mayHaveSent, true);
  assert.equal(result.lastProcessingFailure.status, "failed");
});
for (const [name, reply] of [
  ["bom", "\ufeff" + response()],
  ["malformed", "{"],
  ["mismatched", response({ publicationSequence: 2 })],
  ["unknown-pair", response({ reason: "other" })],
  ["oversized", "x".repeat(2048)],
  ["invalid-utf8", Buffer.from([0xc3, 0x28])],
  ["binary", Buffer.from(response())],
])
  test(`${name} response stops attempts and retains unresolved intent`, async (t) => {
    const f = await fixture(t, (ws) =>
      ws.send(reply, { binary: name === "binary" }),
    );
    const r = await producer(t, { ...f, maxReceiptBytes: 1024 }).deliver(
      publication,
    );
    assert.equal(r.kind, "unresolved");
    assert.equal(r.reason, "protocolFailure");
    assert.equal(r.mayHaveSent, true);
    assert.equal(r.attempts, 1);
    assert.equal(r.publication.bytes, raw);
  });
test("correlated identity conflict is receipt evidence with no automatic retry", async (t) => {
  const f = await fixture(t, (ws) =>
    ws.send(
      response({ status: "rejected", reason: "identityConflict", version: 0 }),
    ),
  );
  const r = await producer(t, f).deliver(publication);
  assert.equal(r.kind, "receipt");
  assert.equal(r.receipt.version, "0");
  assert.equal(r.receipt.durable, false);
  assert.equal(f.received.length, 1);
});
test("already aborted and closed producers send nothing; close is terminal", async (t) => {
  const f = await fixture(t, () => assert.fail("must not send"));
  const p = producer(t, f);
  const c = new AbortController();
  c.abort();
  assert.deepEqual(await p.deliver(publication, c.signal), {
    kind: "unresolved",
    publication,
    reason: "aborted",
    attempts: 0,
    mayHaveSent: false,
  });
  p.close();
  p.close();
  assert.equal((await p.deliver(publication)).reason, "closed");
  assert.equal(f.received.length, 0);
});
for (const cancel of ["abort", "close"])
  test(`${cancel} after send preserves uncertainty and closes the socket`, async (t) => {
    const c = new AbortController();
    let p;
    let closed;
    const f = await fixture(t, (ws) => {
      closed = once(ws, "close");
      if (cancel === "abort") c.abort();
      else p.close();
    });
    p = producer(t, f);
    const r = await p.deliver(publication, c.signal);
    assert.equal(r.kind, "unresolved");
    assert.equal(r.mayHaveSent, true);
    assert.equal(r.reason, cancel === "abort" ? "aborted" : "closed");
    await closed;
  });
test("concurrent delivery is rejected without another send; caller mutation cannot change settings", async (t) => {
  let release;
  const seen = new Promise((r) => (release = r));
  let socket;
  const f = await fixture(t, (ws) => {
    socket = ws;
    release();
  });
  const settings = { ...f };
  const p = producer(t, settings);
  settings.origin = "http://127.0.0.1:1";
  settings.bearer = "changed";
  const first = p.deliver(publication);
  await seen;
  await assert.rejects(p.deliver(publication), /one active/);
  socket.send(response());
  assert.equal((await first).kind, "receipt");
  assert.equal(f.received.length, 1);
});
test("a silent receiver cannot start a retry when the backoff does not fit", async (t) => {
  let clock = 0;
  t.mock.method(performance, "now", () => clock);
  t.mock.timers.enable({ apis: ["setTimeout"] });
  const received = Promise.withResolvers();
  const f = await fixture(t, (ws, _request, count) => {
    if (count === 1) received.resolve();
    else ws.send(response());
  });
  const delivery = producer(t, {
    ...f,
    stepTimeoutMs: 40,
    episodeTimeoutMs: 80,
  }).deliver(publication);
  await received.promise;
  clock = 79.5;
  t.mock.timers.tick(40); // Expire the silent attempt only after the server received it.
  await new Promise((resolve) => setImmediate(resolve));
  t.mock.timers.tick(1); // Wake the clipped backoff while the monotonic clock is still before 80.
  const r = await delivery;
  assert.equal(r.kind, "unresolved");
  assert.equal(r.reason, "deadline");
  assert.equal(r.attempts, 1);
  assert.equal(r.mayHaveSent, true);
  assert.deepEqual(f.received, [raw]);
});
for (const status of [301, 401, 403, 404, 503])
  test(`HTTP ${status} upgrade response follows retry policy and never sends`, async (t) => {
    const server = createServer();
    let attempts = 0;
    server.on("upgrade", (_req, socket) => {
      attempts++;
      socket.end(
        `HTTP/1.1 ${status} Refused\r\nContent-Length: 0\r\nLocation: http://127.0.0.1:1/events\r\n\r\n`,
      );
    });
    server.listen(0, "127.0.0.1");
    await once(server, "listening");
    t.after(() => new Promise((r) => server.close(r)));
    const r = await producer(t, {
      origin: `http://127.0.0.1:${server.address().port}`,
      bearer: "fixture-operator-token-at-least-32-characters",
      maxAttempts: 2,
    }).deliver(publication);
    assert.equal(r.kind, "unresolved");
    assert.equal(r.mayHaveSent, false);
    assert.equal(attempts, status === 503 ? 2 : 1);
    assert.equal(
      r.reason,
      status === 401 || status === 403
        ? "accessRefused"
        : status === 503
          ? "network"
          : "protocolFailure",
    );
  });
test("configuration and preparation failures occur before network work", async () => {
  for (const origin of [
    "http://localhost:1234",
    "https://127.0.0.1:1234",
    "http://127.0.0.1",
    "http://127.0.0.1:0",
    "http://127.0.0.1:65536",
    "http://127.0.0.1:1234/",
    "http://127.0.0.1:1234?x",
  ])
    assert.throws(() =>
      createProducer({
        origin,
        bearer: "fixture-operator-token-at-least-32-characters",
      }),
    );
  const valid = {
    origin: "http://127.0.0.1:1234",
    bearer: "fixture-operator-token-at-least-32-characters",
  };
  for (const patch of [
    { maxAttempts: 4 },
    { stepTimeoutMs: 5001 },
    { episodeTimeoutMs: 30001 },
    { maxReceiptBytes: 0 },
    { bearer: "bad\nvalue" },
  ])
    assert.throws(() => createProducer({ ...valid, ...patch }));
  const p = createProducer({ ...valid, maxPublicationBytes: 10 });
  await assert.rejects(p.deliver(publication), /byte limit/);
  p.close();
  const other = createProducer(valid);
  await assert.rejects(other.deliver({ ...publication }), /preparePublication/);
  other.close();
});

for (const code of [1002, 1003, 1007, 1008, 1009])
  test(`terminal close ${code} never retries`, async (t) => {
    const f = await fixture(t, (ws) => ws.close(code));
    const r = await producer(t, f).deliver(publication);
    assert.equal(r.kind, "unresolved");
    assert.equal(r.attempts, 1);
    assert.equal(r.reason, code === 1008 ? "accessRefused" : "protocolFailure");
  });
test("invalid abort signal cannot poison later delivery", async (t) => {
  const f = await fixture(t, (ws) => ws.send(response()));
  const p = producer(t, f);
  await assert.rejects(p.deliver(publication, {}));
  assert.equal((await p.deliver(publication)).kind, "receipt");
});
test("malformed handshake is terminal and never sends publication", async (t) => {
  const server = createServer();
  let attempts = 0;
  server.on("upgrade", (_req, socket) => {
    attempts++;
    socket.end(
      "HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Accept: incorrect\r\n\r\n",
    );
  });
  server.listen(0, "127.0.0.1");
  await once(server, "listening");
  t.after(() => new Promise((r) => server.close(r)));
  const r = await producer(t, {
    origin: `http://127.0.0.1:${server.address().port}`,
    bearer: "fixture-operator-token-at-least-32-characters",
  }).deliver(publication);
  assert.equal(r.kind, "unresolved");
  assert.equal(r.reason, "protocolFailure");
  assert.equal(r.mayHaveSent, false);
  assert.equal(attempts, 1);
});
for (const phase of ["open", "receipt"])
  test(`monotonic deadline prevents late ${phase} even before timer dispatch`, async (t) => {
    let clock = 0;
    t.mock.method(performance, "now", () => clock);
    const server = createServer();
    const wss = new WebSocketServer({ server });
    let sends = 0;
    wss.on("connection", (ws) => {
      ws.on("error", () => {});
      if (phase === "open") clock = 200;
      ws.on("message", () => {
        sends++;
        clock = 200;
        ws.send(response());
      });
    });
    server.listen(0, "127.0.0.1");
    await once(server, "listening");
    t.after(async () => {
      for (const ws of wss.clients) ws.terminate();
      await new Promise((r) => wss.close(r));
      await new Promise((r) => server.close(r));
    });
    const r = await producer(t, {
      origin: `http://127.0.0.1:${server.address().port}`,
      bearer: "fixture-operator-token-at-least-32-characters",
      maxAttempts: 1,
      stepTimeoutMs: 100,
      episodeTimeoutMs: 100,
    }).deliver(publication);
    assert.equal(r.kind, "unresolved");
    assert.equal(r.reason, "deadline");
    assert.equal(r.mayHaveSent, phase === "receipt");
    assert.equal(sends, phase === "receipt" ? 1 : 0);
  });
test("attempt setup cannot extend the absolute episode deadline", async (t) => {
  let reads = 0;
  t.mock.method(performance, "now", () => (++reads >= 4 ? 200 : 0));
  const f = await fixture(t, () =>
    assert.fail("expired episode must not send"),
  );
  const r = await producer(t, {
    ...f,
    maxAttempts: 1,
    stepTimeoutMs: 100,
    episodeTimeoutMs: 100,
  }).deliver(publication);
  assert.equal(r.kind, "unresolved");
  assert.equal(r.reason, "deadline");
  assert.equal(r.mayHaveSent, false);
  assert.equal(f.received.length, 0);
});

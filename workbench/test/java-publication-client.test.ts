import assert from "node:assert/strict";
import { once } from "node:events";
import { createServer } from "node:http";
import test from "node:test";
import { WebSocketServer, type WebSocket } from "ws";

import { probe, token, raw } from "./support/java-publication-probe.js";
const evidence = {
  status: "committed",
  reason: "sqlite",
  stream: { sourceId: "feed", epoch: "run", sourceEntityId: "item" },
  publicationSequence: 1,
  version: 1,
  changedViews: ["view"],
  targets: [
    {
      viewId: "view",
      entityId: "item",
      status: "accepted",
      reason: null,
      changedFields: ["value"],
      fields: [
        { field: "value", status: "accepted", reason: null, changed: true },
      ],
    },
  ],
};

async function fixture(
  t: test.TestContext,
  handler: (socket: WebSocket, count: number) => void,
) {
  const server = createServer();
  const ws = new WebSocketServer({ server });
  let count = 0;
  ws.on("connection", (socket, request) => {
    assert.equal(request.headers.authorization, `Bearer ${token}`);
    assert.equal(request.url, "/events");
    assert.equal(request.headers.origin, undefined);
    socket.on("message", (bytes) => {
      assert.equal(bytes.toString(), raw);
      handler(socket, ++count);
    });
  });
  server.listen(0, "127.0.0.1");
  await once(server, "listening");
  t.after(() => {
    for (const socket of ws.clients) socket.terminate();
    ws.close();
    server.closeAllConnections();
    server.close();
  });
  const address = server.address();
  assert.ok(address && typeof address !== "string");
  return `http://127.0.0.1:${address.port}`;
}

test(
  "Java client keeps exact original bytes across a lost receipt and requires field evidence",
  { timeout: 20000 },
  async (t) => {
    const origin = await fixture(t, (socket, count) => {
      if (count === 1) socket.terminate();
      else
        socket.send(
          JSON.stringify({
            ...evidence,
            status: "duplicate",
            reason: "alreadyCommitted",
            changedViews: [],
          }),
        );
    });
    const result = await (await probe(origin)).done;
    assert.equal(result.kind, "receipt");
    assert.equal(result.attempts, 2);
    assert.equal(result.durable, true);
    assert.equal(result.assessment, "passed");
  },
);

for (const kind of [
  "mismatch",
  "binary",
  "oversize",
  "malformed",
  "BOM",
  "invalidUTF8",
] as const) {
  test(
    `Java client stops on ${kind} receipt`,
    { timeout: 20000 },
    async (t) => {
      const origin = await fixture(t, (socket) => {
        if (kind === "binary")
          socket.send(Buffer.from(JSON.stringify(evidence)));
        else if (kind === "invalidUTF8")
          socket.send(Buffer.from([0xff]), { binary: false });
        else if (kind === "oversize") socket.send("x".repeat(501));
        else if (kind === "malformed") socket.send("{broken");
        else if (kind === "BOM")
          socket.send("\ufeff" + JSON.stringify(evidence));
        else
          socket.send(JSON.stringify({ ...evidence, publicationSequence: 2 }));
      });
      const result = await (await probe(origin, { maxBytes: 500 })).done;
      assert.equal(result.kind, "unresolved");
      assert.equal(result.reason, "PROTOCOL_FAILURE");
      assert.equal(result.attempts, 1);
      assert.equal(result.mayHaveSent, true);
    },
  );
}

for (const command of ["close", "interrupt"] as const) {
  test(
    `Java client ${command} cancels a sent publication without losing ambiguity`,
    { timeout: 20000 },
    async (t) => {
      let observed!: () => void;
      const arrived = new Promise<void>((resolve) => {
        observed = resolve;
      });
      const origin = await fixture(t, () => observed());
      const running = await probe(origin);
      await arrived;
      running.child.stdin.write(command + "\n");
      const result = await running.done;
      assert.equal(result.kind, "unresolved");
      assert.equal(result.reason, command === "close" ? "CLOSED" : "ABORTED");
      assert.equal(result.mayHaveSent, true);
      assert.equal(result.attempts, 1);
    },
  );
}

test(
  "Java client retains processing-failure receipt evidence",
  { timeout: 20000 },
  async (t) => {
    const origin = await fixture(t, (socket) =>
      socket.send(
        JSON.stringify({
          ...evidence,
          status: "failed",
          reason: "processingFailure",
          version: null,
          changedViews: [],
          targets: [],
        }),
      ),
    );
    const result = await (
      await probe(origin, { attempts: 1, step: 3000 })
    ).done;
    assert.equal(result.kind, "unresolved");
    assert.equal(result.reason, "PROCESSING_FAILURE");
    assert.equal(result.attempts, 1);
    assert.equal(result.processingFailure, true);
  },
);

test(
  "Java client cannot extend an episode through retries",
  { timeout: 20000 },
  async (t) => {
    const origin = await fixture(t, () => {});
    const result = await (
      await probe(origin, { episode: 600, step: 300 })
    ).done;
    assert.equal(result.kind, "unresolved");
    assert.equal(result.reason, "DEADLINE");
    assert.ok(result.attempts >= 1 && result.attempts <= 2);
  },
);

for (const surplus of [0, 1]) {
  test(
    `Java client bounds cumulative multibyte fragmented receipts (${surplus})`,
    { timeout: 20000 },
    async (t) => {
      const body = JSON.stringify({
        ...evidence,
        targets: [
          ...evidence.targets,
          { ...evidence.targets[0], viewId: "café" },
        ],
      });
      const origin = await fixture(t, (socket) => {
        const point = body.indexOf("é") + 1;
        socket.send(body.slice(0, point), { fin: false });
        socket.send(body.slice(point), { fin: true });
      });
      const result = await (
        await probe(origin, { maxBytes: Buffer.byteLength(body) - surplus })
      ).done;
      assert.equal(result.kind, surplus ? "unresolved" : "receipt");
      if (surplus) assert.equal(result.reason, "PROTOCOL_FAILURE");
    },
  );
}

for (const status of [401, 403, 302, 503]) {
  test(
    `Java client classifies HTTP ${status} before sending`,
    { timeout: 20000 },
    async (t) => {
      const server = createServer();
      server.on("upgrade", (_request, socket) =>
        socket.end(
          `HTTP/1.1 ${status} Refused\r\nContent-Length: 0\r\nConnection: close\r\n\r\n`,
        ),
      );
      server.listen(0, "127.0.0.1");
      await once(server, "listening");
      t.after(() => {
        server.closeAllConnections();
        server.close();
      });
      const address = server.address();
      assert.ok(address && typeof address !== "string");
      const result = await (
        await probe(`http://127.0.0.1:${address.port}`)
      ).done;
      assert.equal(result.kind, "unresolved");
      assert.equal(
        result.reason,
        status === 503
          ? "NETWORK"
          : status === 302
            ? "PROTOCOL_FAILURE"
            : "ACCESS_REFUSED",
      );
      assert.equal(result.attempts, status === 503 ? 3 : 1);
      assert.equal(result.mayHaveSent, false);
    },
  );
}

for (const command of ["close", "interrupt"] as const) {
  test(
    `Java client ${command} cancels a pending handshake`,
    { timeout: 20000 },
    async (t) => {
      const server = createServer();
      let observed!: () => void;
      const arrived = new Promise<void>((resolve) => {
        observed = resolve;
      });
      const sockets = new Set<import("node:stream").Duplex>();
      server.on("upgrade", (_request, socket) => {
        sockets.add(socket);
        observed();
      });
      server.listen(0, "127.0.0.1");
      await once(server, "listening");
      t.after(() => {
        for (const socket of sockets) socket.destroy();
        server.close();
      });
      const address = server.address();
      assert.ok(address && typeof address !== "string");
      const running = await probe(`http://127.0.0.1:${address.port}`);
      await arrived;
      running.child.stdin.write(command + "\n");
      const result = await running.done;
      assert.equal(result.reason, command === "close" ? "CLOSED" : "ABORTED");
      assert.equal(result.mayHaveSent, false);
      assert.equal(result.attempts, 1);
    },
  );
}

test(
  "Java client never follows a redirect carrying its bearer",
  { timeout: 20000 },
  async (t) => {
    let followed = 0;
    const destinationServer = createServer((_request, response) => {
      followed++;
      response.end();
    });
    destinationServer.on("upgrade", (_request, socket) => {
      followed++;
      socket.destroy();
    });
    destinationServer.listen(0, "127.0.0.1");
    await once(destinationServer, "listening");
    t.after(() => {
      destinationServer.closeAllConnections();
      destinationServer.close();
    });
    const destinationAddress = destinationServer.address();
    assert.ok(destinationAddress && typeof destinationAddress !== "string");
    const destination = `http://127.0.0.1:${destinationAddress.port}`;
    const server = createServer();
    server.on("upgrade", (_request, socket) =>
      socket.end(
        `HTTP/1.1 302 Found\r\nLocation: ${destination}/events\r\nContent-Length: 0\r\nConnection: close\r\n\r\n`,
      ),
    );
    server.listen(0, "127.0.0.1");
    await once(server, "listening");
    t.after(() => {
      server.closeAllConnections();
      server.close();
    });
    const address = server.address();
    assert.ok(address && typeof address !== "string");
    const result = await (await probe(`http://127.0.0.1:${address.port}`)).done;
    assert.equal(result.reason, "PROTOCOL_FAILURE");
    assert.equal(result.attempts, 1);
    assert.equal(followed, 0);
  },
);

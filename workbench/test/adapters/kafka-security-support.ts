import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { createHash, X509Certificate } from "node:crypto";
import { once } from "node:events";
import { readFile } from "node:fs/promises";
import { join } from "node:path";
import { createInterface } from "node:readline";
import type { TestContext } from "node:test";
import WebSocket, { WebSocketServer } from "ws";
import { bearer, port, root } from "./kafka-support.js";

interface Details {
  bootstrap: string;
  topic: string;
  group: string;
  clusterId: string;
  topicId: string;
  caFile: string;
  wrongCaFile: string;
}
export async function secureBroker(
  t: TestContext,
  directory: string,
  password: string,
) {
  const fixture = spawn(
    "python3",
    [
      join(root, "test/secure-broker.py"),
      String(await port()),
      join(directory, "tls"),
    ],
    {
      env: { ...process.env, ZOOGLASS_KAFKA_PASSWORD: password },
    },
  );
  const lines = createInterface({ input: fixture.stdout })[
    Symbol.asyncIterator
  ]();
  let stderr = "";
  let overlap = "";
  let leaked = false;
  fixture.stderr.setEncoding("utf8");
  fixture.stderr.on("data", (chunk: string) => {
    const window = overlap + chunk;
    leaked ||= window.includes(password);
    overlap = window.slice(1 - password.length);
    stderr = (stderr + chunk).slice(-16384);
  });
  const diagnostics = () =>
    leaked ? "Credential found in fixture diagnostics" : stderr;
  const done = once(fixture, "close");
  t.after(async () => {
    fixture.stdin.end();
    const [code] = await done;
    assert.ok(!leaked, "Credential found in fixture diagnostics");
    assert.equal(code, 0, diagnostics());
  });
  async function next<T>(ms: number): Promise<T> {
    const timer = setTimeout(() => fixture.kill("SIGTERM"), ms);
    try {
      const line = await lines.next();
      if (line.done) throw new Error("Secure broker stopped: " + diagnostics());
      assert.ok(!line.value.includes(password));
      return JSON.parse(line.value) as T;
    } finally {
      clearTimeout(timer);
    }
  }
  return {
    details: await next<Details>(100000),
    async command(request: string | { checkLogSecrets: string[] }) {
      fixture.stdin.write(
        (typeof request === "string" ? request : JSON.stringify(request)) +
          "\n",
      );
      return next<{ offset?: number | null }>(30000);
    },
  };
}
export async function recordingRelay(t: TestContext, operatorPort: number) {
  const server = new WebSocketServer({ host: "127.0.0.1", port: 0 });
  await once(server, "listening");
  const address = server.address();
  assert.ok(typeof address !== "string");
  const sent: string[] = [];
  const upstreams = new Set<WebSocket>();
  server.on("connection", (client, request) => {
    assert.equal(request.headers.authorization, "Bearer " + bearer);
    const upstream = new WebSocket(
      "ws://127.0.0.1:" + operatorPort + "/events",
      { headers: { Authorization: "Bearer " + bearer } },
    );
    upstreams.add(upstream);
    client.on("error", () => {});
    upstream.on("error", () => client.terminate());
    client.on("close", () => {
      upstreams.delete(upstream);
      upstream.terminate();
    });
    client.on("message", (bytes) => {
      const text = bytes.toString();
      sent.push(text);
      if (upstream.readyState === WebSocket.OPEN) upstream.send(text);
      else upstream.once("open", () => upstream.send(text));
    });
    upstream.on("message", (bytes) => client.send(bytes.toString()));
  });
  t.after(async () => {
    for (const ws of server.clients) ws.terminate();
    for (const ws of upstreams) ws.terminate();
    await new Promise<void>((resolve) => server.close(() => resolve()));
  });
  return { sent, origin: "http://127.0.0.1:" + address.port };
}
export async function fingerprint(file: string) {
  return createHash("sha256")
    .update(new X509Certificate(await readFile(file)).raw)
    .digest("hex");
}

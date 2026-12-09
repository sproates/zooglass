import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { once } from "node:events";
import { mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import { get } from "node:https";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import type { TestContext } from "node:test";
import WebSocket, { WebSocketServer } from "ws";
import {
  bearer,
  classpath,
  execute,
  java,
  root,
  startBroker,
} from "./kafka-support.js";
import { protectedAuthority } from "../browser/support/protected-authority.js";
import {
  startZooGlassSession,
  type ZooGlassSession,
} from "../../src/service/zooglass-session.js";

export interface ExampleInput {
  topic: string;
  entity: string;
  payload: { status: string };
}
export interface ExampleEntry {
  topic: string;
  record_offset: number;
  state: string;
  publication: string;
  receipt: string | null;
}

// Qualification-only relay: hold a real receipt after commit, never invent an outcome.
export async function receiptRelay(
  t: Pick<TestContext, "after">,
  operatorPort: number,
) {
  const server = new WebSocketServer({ host: "127.0.0.1", port: 0 });
  await once(server, "listening");
  const address = server.address();
  assert.ok(address && typeof address !== "string");
  const upstreams = new Set<WebSocket>(),
    sent: string[] = [],
    receipts: string[] = [];
  let hold = false,
    observe: ((raw: string) => void) | undefined;
  server.on("connection", (client, request) => {
    assert.equal(request.headers.authorization, "Bearer " + bearer);
    const upstream = new WebSocket(`ws://127.0.0.1:${operatorPort}/events`, {
      headers: { Authorization: "Bearer " + bearer },
    });
    upstreams.add(upstream);
    client.on("error", () => {});
    upstream.on("error", () => client.terminate());
    client.on("close", () => {
      upstreams.delete(upstream);
      upstream.terminate();
    });
    client.on("message", (bytes) => {
      const raw = bytes.toString();
      sent.push(raw);
      if (upstream.readyState === WebSocket.OPEN) upstream.send(raw);
      else upstream.once("open", () => upstream.send(raw));
    });
    upstream.on("message", (bytes) => {
      const raw = bytes.toString();
      receipts.push(raw);
      if (hold) observe?.(raw);
      else client.send(raw);
    });
  });
  t.after(async () => {
    for (const socket of server.clients) socket.terminate();
    for (const socket of upstreams) socket.terminate();
    await new Promise<void>((done) => server.close(() => done()));
  });
  return {
    sent,
    receipts,
    origin: `http://127.0.0.1:${address.port}`,
    holdNext() {
      hold = true;
      return new Promise<string>((done) => {
        observe = done;
      });
    },
    release() {
      hold = false;
      observe = undefined;
    },
  };
}

export async function orderExample(t: TestContext) {
  await execute("python3", [join(root, "artifacts.py"), "--check"]);
  const example = resolve("../examples/kafka-orders");
  const read = async (name: string) =>
    JSON.parse(await readFile(join(example, name), "utf8"));
  const configuration = await read("zooglass.json"),
    config = await read("adapter.example.json");
  const inputs = (await read("inputs.json")) as ExampleInput[];
  const directory = await mkdtemp(join(tmpdir(), "kafka-orders-"));
  let service: ZooGlassSession | undefined;
  t.after(async () => {
    await service?.close();
    await rm(directory, { recursive: true, force: true });
  });
  const bootstrap = await startBroker(t),
    authority = await protectedAuthority(t);
  let operatorPort = 0;
  const group = "orders-example-" + Date.now();
  const fixture = (topic: string, command: string, args: string[] = []) =>
    java("BrokerFixture", [bootstrap, command, topic, group, ...args]);
  for (const topic of config.topics) {
    const identity = JSON.parse(
      (await fixture(topic.name, "create-one")).stdout,
    );
    topic.topicId = identity.topicId;
    config.clusterId = identity.cluster;
  }
  const options = {
    javaOptions: ["-XX:-UseBASE64Intrinsics"],
    configuration,
    databasePath: join(directory, "runtime.sqlite"),
    protectedAccess: {
      keyStore: authority.store,
      keyStorePassword: authority.password,
      trustStore: authority.trustStore,
      trustStorePassword: authority.password,
      tenant: "acceptance",
      policyUrl: authority.origin + "/policy",
      serviceToken: authority.serviceToken,
      origin: authority.origin,
      operatorPort,
      operatorToken: bearer,
    },
  };
  async function start() {
    assert.equal(service, undefined);
    service = await startZooGlassSession(options);
    operatorPort = Number(new URL(service.operatorBaseUrl!).port);
    // Restarts preserve the adapter origin selected by the initial live listener.
    options.protectedAccess!.operatorPort = operatorPort;
  }
  async function stop() {
    assert.ok(service);
    await service.close({ requireOrderly: true });
    service = undefined;
  }
  await start();
  const relay = await receiptRelay(t, operatorPort);
  Object.assign(config, { bootstrap, groupId: group, origin: relay.origin });
  const file = join(directory, "adapter.json"),
    journal = join(directory, "journal");
  await writeFile(file, JSON.stringify(config));
  const ca = await readFile(join(dirname(authority.store), "certificate.pem"));
  async function snapshot(entity: string) {
    assert.ok(service);
    const text = await new Promise<string>((done, reject) => {
      const request = get(
        service!.baseUrl + "/views/orders/" + entity,
        { ca, headers: { Authorization: "Bearer viewer" } },
        (response) => {
          let body = "";
          response.on("data", (chunk) => {
            body += chunk;
          });
          response.on("end", () =>
            response.statusCode === 200
              ? done(body)
              : reject(new Error("Snapshot refused: " + response.statusCode)),
          );
        },
      );
      request.on("error", reject);
      request.setTimeout(5000, () =>
        request.destroy(new Error("Snapshot deadline")),
      );
    });
    return JSON.parse(text);
  }
  const args = (command: string) => [command, file, journal, "1"];
  return {
    inputs,
    relay,
    snapshot,
    start,
    stop,
    run: (command = "run") => java("KafkaInput", args(command)),
    async emit(index: number) {
      const input = inputs[index];
      return Number(
        (
          await fixture(input.topic, "emit", [
            input.entity,
            JSON.stringify(input.payload),
          ])
        ).stdout.trim(),
      );
    },
    async checkpoints() {
      const result: Record<string, number> = {};
      for (const name of ["orders", "payments", "deliveries"])
        result[name] = Number(
          (await fixture(name, "checkpoint-one")).stdout.trim(),
        );
      return result;
    },
    async entries(): Promise<ExampleEntry[]> {
      return JSON.parse(
        (
          await execute("python3", [
            "-c",
            "import sqlite3,json,sys; c=sqlite3.connect('file:'+sys.argv[1]+'?mode=ro',uri=True); c.row_factory=sqlite3.Row; print(json.dumps([dict(r) for r in c.execute('select topic,record_offset,state,cast(publication as text) publication,receipt from entries order by topic,record_offset')]))",
            join(journal, "journal.sqlite"),
          ])
        ).stdout,
      );
    },
    spawnAdapter() {
      const child = spawn(
        "java",
        [
          "-XX:-UseBASE64Intrinsics",
          "--enable-native-access=ALL-UNNAMED",
          "-cp",
          classpath,
          "io.zooglass.kafka.KafkaInput",
          ...args("run"),
        ],
        { env: { ...process.env, ZOOGLASS_OPERATOR_TOKEN: bearer } },
      );
      let diagnostics = "";
      child.stdout.resume();
      child.stderr.on("data", (chunk) => {
        diagnostics = (diagnostics + chunk).slice(-8192);
      });
      const closed = once(child, "close");
      t.after(async () => {
        if (child.exitCode === null && child.signalCode === null)
          child.kill("SIGKILL");
        await closed;
      });
      return { child, closed, diagnostics: () => diagnostics };
    },
  };
}

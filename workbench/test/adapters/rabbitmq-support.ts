import assert from "node:assert/strict";
import { spawn, execFile } from "node:child_process";
import { once } from "node:events";
import { mkdtemp, readFile, readdir, rm, writeFile } from "node:fs/promises";
import { createServer, get, request } from "node:https";
import { createServer as tcpServer } from "node:net";
import { tmpdir } from "node:os";
import { basename, dirname, join, resolve, delimiter } from "node:path";
import { promisify } from "node:util";
import type { TestContext } from "node:test";
import WebSocket, { WebSocketServer } from "ws";
import { protectedAuthority } from "../browser/support/protected-authority.js";
import {
  RabbitFixtureCleanup,
  startRecoveryBroker,
} from "./rabbitmq-fixture-process.js";
import { startZooGlassSession } from "../../src/service/zooglass-session.js";
import { releaseService } from "../release/mixed-inputs.js";
import type { RuntimeConfiguration } from "../../src/service/runtime-contract.js";

interface RabbitExample {
  configuration: RuntimeConfiguration;
  adapter: Record<string, unknown> & {
    security: { profile: string; principal: string; caSha256: string };
  };
}

const execute = promisify(execFile);
const root = resolve("../adapters/rabbitmq");
const bearer = "fixture-operator-token-at-least-32-characters";
const classpath = [
  "target/classes",
  "target/test-classes",
  "target/dependency/*",
]
  .map((p) => join(root, p))
  .join(delimiter);
const javaArgs = [
  "--enable-native-access=ALL-UNNAMED",
  "-Djava.net.preferIPv4Stack=true",
  "-Xmx64m",
  "-cp",
  classpath,
];
export async function until(check: () => Promise<boolean>, detail: string) {
  const deadline = Date.now() + 10000;
  while (!(await check())) {
    assert.ok(Date.now() < deadline, detail);
    await new Promise((resolve) => setTimeout(resolve, 30));
  }
}
async function port() {
  const server = tcpServer();
  server.listen(0, "127.0.0.1");
  await once(server, "listening");
  const address = server.address();
  assert.ok(address && typeof address !== "string");
  await new Promise<void>((resolve) => server.close(() => resolve()));
  return address.port;
}
export async function rabbitFixture(
  t: TestContext,
  requiredField = "state",
  storage: "sqlite" | "memory" = "sqlite",
) {
  const cleanup = new RabbitFixtureCleanup(t);
  return cleanup.acquiring(() =>
    startRabbitFixture(cleanup, requiredField, storage),
  );
}

export async function startRabbitFixture(
  cleanup: RabbitFixtureCleanup,
  requiredField: string,
  storage: "sqlite" | "memory",
  example?: RabbitExample,
) {
  const selected = await releaseService();
  if (selected) await cleanup.after(selected.verify);
  await execute("python3", [join(root, "artifacts.py"), "--check"], {
    timeout: 15000,
    signal: cleanup.signal,
  });
  const directory = await mkdtemp(join(tmpdir(), "rabbit-recovery-"));
  await cleanup.after(() => rm(directory, { recursive: true, force: true }));
  const metadata = await startRecoveryBroker(
    cleanup,
    join(root, "test/serve.py"),
    example ? ["--mixed-orders"] : [],
  );
  const ca = await readFile(join(metadata.directory, "ca.pem"));
  const authority = await protectedAuthority(cleanup);
  const viewerCa = await readFile(
    join(dirname(authority.store), "certificate.pem"),
  );
  const operatorPort = await port();
  const options = {
    signal: cleanup.signal,
    serviceDirectory:
      selected?.directory ?? process.env.ZOOGLASS_PREPARED_SERVICE,
    configuration: example?.configuration ?? {
      contractVersion: 2 as const,
      storage,
      maxStreams: 10,
      identityWindow: 10,
      maxHistoryEntries: 10,
      sources: [{ id: "orders", epoch: "first" }],
      views: [
        {
          id: "orders",
          fields: {
            state: {
              sourceId: "orders",
              type: "order",
              mode: "latestBySequence" as const,
            },
          },
        },
      ],
    },
    databasePath:
      (example?.configuration.storage ?? storage) === "sqlite"
        ? join(directory, "runtime.sqlite")
        : undefined,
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
  async function startService() {
    await selected?.verify();
    const instance = await startZooGlassSession(options);
    await cleanup.after(() => instance.close({ requireOrderly: !!selected }));
    cleanup.signal.throwIfAborted();
    return instance;
  }
  let service = await startService();
  const journal = join(directory, "journal");
  async function rows(): Promise<
    {
      entity: string;
      revision: number;
      state: string;
      publication: string;
      receipt: string | null;
      reason: string | null;
    }[]
  > {
    const { stdout } = await execute(
      "python3",
      [
        "-c",
        "import sqlite3,json,sys; c=sqlite3.connect(sys.argv[1]); c.row_factory=sqlite3.Row; print(json.dumps([dict(r) for r in c.execute('select entity,revision,state,cast(publication as text) publication,receipt,reason from entries order by rowid')]))",
        join(journal, "journal.sqlite"),
      ],
      { timeout: 5000 },
    );
    return JSON.parse(stdout);
  }
  let holdReceipts = false,
    holdAfterResolve = false;
  let intentGateCheck = 0,
    admissionChecks = 0;
  const publications: string[] = [],
    receipts: string[] = [];
  let resolvedGate = false;
  const relay = new WebSocketServer({ host: "127.0.0.1", port: 0 });
  await once(relay, "listening");
  const relayAddress = relay.address();
  assert.ok(relayAddress && typeof relayAddress !== "string");
  const upstreams = new Set<WebSocket>();
  const withheld = new Map<WebSocket, string>();
  relay.on("connection", (downstream) => {
    const upstream = new WebSocket(`ws://127.0.0.1:${operatorPort}/events`, {
      headers: { Authorization: `Bearer ${bearer}` },
    });
    upstreams.add(upstream);
    downstream.on("error", () => {});
    upstream.on("error", () => downstream.terminate());
    downstream.on("close", () => {
      upstreams.delete(upstream);
      withheld.delete(downstream);
      upstream.terminate();
    });
    downstream.on("message", (data) => {
      const text = data.toString();
      publications.push(text);
      if (upstream.readyState === WebSocket.OPEN) upstream.send(text);
      else upstream.once("open", () => upstream.send(text));
    });
    upstream.on("message", (data) => {
      receipts.push(data.toString());
      if (holdReceipts) withheld.set(downstream, data.toString());
      else if (downstream.readyState === WebSocket.OPEN)
        downstream.send(data.toString());
    });
  });
  await cleanup.after(async () => {
    for (const s of relay.clients) s.terminate();
    for (const s of upstreams) s.terminate();
    await new Promise<void>((resolve) => relay.close(() => resolve()));
  });
  const management = createServer(
    {
      key: await readFile(join(metadata.directory, "server.key")),
      cert: await readFile(join(metadata.directory, "server.pem")),
    },
    (incoming, response) => {
      void (async () => {
        if (incoming.url === "/api/whoami") admissionChecks++;
        if (intentGateCheck > 0 && admissionChecks === intentGateCheck) {
          resolvedGate = true;
          return;
        }
        if (
          holdAfterResolve &&
          (await rows()).some((r) => r.state === "resolved")
        ) {
          resolvedGate = true;
          return;
        }
        const upstream = request(
          {
            hostname: "localhost",
            family: 4,
            port: metadata.managementPort,
            path: incoming.url,
            method: "GET",
            ca,
            headers: incoming.headers,
          },
          (reply) => {
            response.writeHead(reply.statusCode ?? 500, reply.headers);
            reply.pipe(response);
          },
        );
        upstream.on("error", () => {
          response.writeHead(502);
          response.end();
        });
        response.on("close", () => {
          if (!response.writableFinished) upstream.destroy();
        });
        upstream.end();
      })().catch(() => {
        response.writeHead(500);
        response.end();
      });
    },
  );
  management.listen(0, "127.0.0.1");
  await once(management, "listening");
  await cleanup.after(async () => {
    management.closeAllConnections();
    await new Promise<void>((resolve) => management.close(() => resolve()));
  });
  const managementAddress = management.address();
  assert.ok(managementAddress && typeof managementAddress !== "string");
  const template = example?.adapter ?? {
    virtualHost: "/input",
    exchange: "events",
    queue: "input",
    routingKeys: ["orders"],
    queueLimits: { messages: 100, bytes: 1048576, consumerTimeoutMs: 60000 },
    source: {
      sourceId: "orders",
      epoch: "first",
      type: "order",
      required: [{ viewId: "orders", field: requiredField }],
    },
    limits: {
      maxRecords: 100,
      maxBytes: 1048576,
      receiptBytes: 4096,
      maxStreams: 100,
    },
    security: { profile: "tls", principal: "adapter" },
  };
  const config = {
    ...template,
    host: "localhost",
    amqpPort: metadata.amqpPort,
    managementPort: managementAddress.port,
    clusterName: "rabbitmq-input-fixture",
    origin: `http://127.0.0.1:${relayAddress.port}`,
    queueContinuity: "new-owned-fixture",
    targetContinuity: "new-owned-fixture",
    security: { ...template.security, caSha256: metadata.caSha256 },
  };
  const configFile = join(directory, "adapter.json");
  await writeFile(configFile, JSON.stringify(config));
  const environment = {
    ...process.env,
    ZOOGLASS_RABBITMQ_PASSWORD: metadata.password,
    ZOOGLASS_RABBITMQ_CA_FILE: join(metadata.directory, "ca.pem"),
    ZOOGLASS_OPERATOR_TOKEN: bearer,
  };
  function args(
    action: string,
    maximum = 1,
    targetContinuity = config.targetContinuity,
  ) {
    return [
      ...javaArgs,
      "io.zooglass.rabbitmq.RabbitInput",
      action,
      configFile,
      journal,
      config.queueContinuity,
      targetContinuity,
      ...(action === "run" || action === "retry" ? [String(maximum)] : []),
    ];
  }
  async function status() {
    const { stdout } = await execute(
      "java",
      [
        ...javaArgs,
        "io.zooglass.rabbitmq.RabbitInput",
        "status",
        configFile,
        journal,
      ],
      { timeout: 10000 },
    );
    return stdout.trim();
  }
  async function run(
    action = "run",
    maximum = 1,
    targetContinuity = config.targetContinuity,
  ) {
    return execute("java", args(action, maximum, targetContinuity), {
      env: environment,
      timeout: 75000,
      maxBuffer: 1024 * 1024,
    });
  }
  async function control(action: string, suffix: string[] = []) {
    return execute(
      "java",
      [
        ...javaArgs,
        "io.zooglass.rabbitmq.BrokerControl",
        configFile,
        action,
        ...suffix,
      ],
      {
        env: {
          ...environment,
          ZOOGLASS_RABBITMQ_PASSWORD: metadata.adminPassword,
        },
        timeout: 10000,
      },
    );
  }
  async function publishBytes(body: Buffer, priority = false) {
    const file = join(directory, "input.json");
    await writeFile(file, body);
    assert.equal(
      (
        await control(priority ? "publish-priority" : "publish", [file])
      ).stdout.trim(),
      "confirmed",
    );
  }
  await run("init");
  return {
    rows,
    run,
    status,
    publications,
    receipts,
    operatorPort,
    operatorToken: bearer,
    publishBytes,
    async snapshot(entity: string) {
      const response = await new Promise<import("node:http").IncomingMessage>(
        (accept, reject) => {
          get(
            service.baseUrl + "/views/orders/" + encodeURIComponent(entity),
            {
              ca: viewerCa,
              headers: { Authorization: "Bearer viewer" },
              signal: AbortSignal.any([
                cleanup.signal,
                AbortSignal.timeout(5000),
              ]),
            },
            accept,
          ).on("error", reject);
        },
      );
      const chunks: Buffer[] = [];
      for await (const chunk of response) chunks.push(chunk);
      assert.equal(response.statusCode, 200);
      return JSON.parse(Buffer.concat(chunks).toString("utf8"));
    },
    dropReceipts(value: boolean) {
      holdReceipts = value;
      if (!value) {
        for (const [socket, receipt] of withheld) {
          if (socket.readyState === WebSocket.OPEN) socket.send(receipt);
        }
        withheld.clear();
      }
    },
    blockBeforeIntent(value: boolean, delivery = 1) {
      // Two startup inspections, then one before intent and one before ack for each delivery.
      intentGateCheck = value ? 3 + (delivery - 1) * 2 : 0;
      admissionChecks = 0;
      resolvedGate = false;
    },
    blockResolved(value: boolean) {
      holdAfterResolve = value;
      resolvedGate = false;
    },
    resolvedBlocked: () => resolvedGate,
    async restart(whileStopped?: (database: string) => Promise<void>) {
      await cleanup.acquiring(async () => {
        await service.close({ requireOrderly: true });
        if (whileStopped) {
          const database = options.databasePath;
          assert.ok(database, "Cold target copies require SQLite");
          const names = await readdir(dirname(database));
          for (const suffix of ["-wal", "-shm", "-journal"]) {
            assert.ok(
              !names.includes(basename(database) + suffix),
              "SQLite sidecar exists after shutdown",
            );
          }
          await whileStopped(database);
        }
        service = await startService();
      });
    },
    async publish(
      entity: string,
      revision: number,
      options: { trailingSpace?: boolean; priority?: boolean } = {},
    ) {
      const body =
        JSON.stringify({
          entityId: entity,
          revision,
          payload: { value: revision },
        }) + (options.trailingSpace ? " " : "");
      await publishBytes(Buffer.from(body), options.priority);
    },
    async consumers() {
      return Number((await control("consumers")).stdout.trim());
    },
    async count() {
      return Number((await control("count")).stdout.trim());
    },
    launch(maximum = 1) {
      cleanup.signal.throwIfAborted();
      const child = spawn("java", args("run", maximum), { env: environment });
      let error = "";
      child.stderr.on("data", (b) => {
        error = (error + b.toString()).slice(-8192);
      });
      child.stdout.resume();
      const done = once(child, "close");
      cleanup.after(async () => {
        if (child.exitCode === null && child.signalCode === null) {
          child.kill("SIGKILL");
          await done;
        }
      });
      return { child, done, error: () => error };
    },
  };
}

import assert from "node:assert/strict";
import test from "node:test";
import { fork } from "node:child_process";
import { once } from "node:events";
import { createServer } from "node:net";
import { get } from "node:https";
import { mkdtemp, readFile, rm } from "node:fs/promises";
import { dirname, join } from "node:path";
import { tmpdir } from "node:os";
import { initialise } from "../../examples/order-outbox/src/database.mjs";
import { OrderStore } from "../../examples/order-outbox/src/store.mjs";
import { dispatchOnce } from "../../examples/order-outbox/src/dispatch.mjs";
import { inspectDatabase } from "../../examples/order-outbox/test/support.mjs";
import { protectedAuthority } from "./browser/support/protected-authority.js";
import {
  startZooGlassSession,
  type ZooGlassSession,
} from "../src/service/zooglass-session.js";
import type { RuntimeConfiguration } from "../src/service/runtime-contract.js";
for (const storage of ["sqlite", "memory"] as const)
  test(
    `durable order outbox recovery against protected ${storage}`,
    { timeout: 60000 },
    async (t) => {
      const authority = await protectedAuthority(t);
      const directory = await mkdtemp(join(tmpdir(), "outbox-service-"));
      const reserve = createServer();
      reserve.listen(0, "127.0.0.1");
      await once(reserve, "listening");
      const address = reserve.address();
      assert.ok(address && typeof address !== "string");
      await new Promise<void>((r) => reserve.close(() => r()));
      const bearer = "fixture-operator-token-at-least-32-characters";
      const config = {
        origin: `http://127.0.0.1:${address.port}`,
        sourceId: "orders",
        epoch: "example-1",
        viewId: "orders",
        field: "status",
        continuity: "history-1",
      };
      const runtime: RuntimeConfiguration = {
        contractVersion: 2,
        storage,
        maxStreams: 10,
        identityWindow: 10,
        maxHistoryEntries: 10,
        sources: [{ id: "orders", epoch: "example-1" }],
        views: [
          {
            id: "orders",
            fields: {
              status: {
                sourceId: "orders",
                type: "order-status",
                mode: "latestBySequence",
              },
            },
          },
        ],
      };
      let stopDispatcher: (() => Promise<NodeJS.Signals | null>) | undefined;
      let service: ZooGlassSession | undefined;
      let app: OrderStore | undefined;
      t.after(async () => {
        try {
          await stopDispatcher?.();
          app?.close();
        } finally {
          try {
            await service?.close();
          } finally {
            await rm(directory, { recursive: true, force: true });
          }
        }
      });
      const start = (database = "runtime.db") =>
        startZooGlassSession({
          configuration: runtime,
          ...(storage === "sqlite"
            ? { databasePath: join(directory, database) }
            : {}),
          protectedAccess: {
            keyStore: authority.store,
            keyStorePassword: authority.password,
            trustStore: authority.trustStore,
            trustStorePassword: authority.password,
            tenant: "acceptance",
            policyUrl: authority.origin + "/policy",
            serviceToken: authority.serviceToken,
            origin: authority.origin,
            operatorPort: address.port,
            operatorToken: bearer,
          },
        });
      service = await start();
      const appPath = join(directory, "application.db");
      initialise(appPath, config);
      app = new OrderStore(appPath, config);
      const command = { commandId: "c1", orderId: "order-1", status: "placed" };
      const originalResult = app.apply(command);
      app.resume("history-1");
      const originalBytes = app.inspect().outbox[0].bytes;
      const ca = await readFile(
        join(dirname(authority.store), "certificate.pem"),
      );
      const snapshot = () =>
        new Promise<{ status: number | undefined; body: string }>(
          (resolve, reject) => {
            const request = get(
              service!.baseUrl + "/views/orders/order-1",
              { ca, headers: { Authorization: "Bearer viewer" } },
              (response) => {
                const chunks: Buffer[] = [];
                response.on("data", (b) => chunks.push(b));
                response.on("end", () =>
                  resolve({
                    status: response.statusCode,
                    body: Buffer.concat(chunks).toString(),
                  }),
                );
              },
            );
            request.on("error", reject);
            request.setTimeout(5000, () =>
              request.destroy(new Error("Snapshot timeout")),
            );
          },
        );
      if (storage === "sqlite") {
        app.close();
        app = undefined;
        const child = fork(
          new URL(
            "../../examples/order-outbox/test/dispatch-child.mjs",
            import.meta.url,
          ),
          [appPath, JSON.stringify(config)],
          {
            env: { ...process.env, ZOOGLASS_OPERATOR_TOKEN: bearer },
            stdio: ["ignore", "ignore", "inherit", "ipc"],
          },
        );
        const closed = new Promise<NodeJS.Signals | null>((resolve) =>
          child.once("close", (_code, signal) => resolve(signal)),
        );
        stopDispatcher = () => {
          if (child.exitCode === null && child.signalCode === null)
            child.kill("SIGKILL");
          return closed;
        };
        const [boundary] = await once(child, "message", {
          signal: AbortSignal.timeout(10000),
        });
        assert.equal(boundary.kind, "before-save");
        assert.equal(boundary.state, "delivered");
        const committed = JSON.parse(boundary.receipt);
        assert.equal(committed.status, "committed");
        assert.equal(committed.reason, "sqlite");
        assert.throws(
          () => new OrderStore(appPath, config),
          (e: NodeJS.ErrnoException) => e.code === "SQLITE_BUSY",
        );
        const visible = await snapshot();
        assert.equal(visible.status, 200);
        assert.deepEqual(JSON.parse(visible.body).data, {
          status: { orderId: "order-1", status: "placed" },
        });
        assert.equal(await stopDispatcher(), "SIGKILL");
        stopDispatcher = undefined;
        const crashed = inspectDatabase(appPath);
        assert.equal(crashed.outbox[0].state, "pending");
        assert.equal(crashed.outbox[0].receipt, null);
        assert.equal(crashed.outbox[0].bytes, originalBytes);
        assert.equal(crashed.orders[0].status, "placed");
        assert.equal(crashed.stream_counters[0].sequence, 1);
        assert.equal(crashed.commands.length, 1);
        await service.close();
        service = await start();
        app = new OrderStore(appPath, config);
        assert.deepEqual(await dispatchOnce(app, bearer), {
          kind: "delivered",
          id: 1,
        });
        const retained = app.inspect().outbox[0];
        const duplicate = JSON.parse(retained.receipt);
        assert.equal(duplicate.status, "duplicate");
        assert.equal(duplicate.reason, "alreadyCommitted");
        assert.equal(duplicate.version, committed.version);
        assert.equal(retained.bytes, originalBytes);
        assert.deepEqual(app.apply(command), originalResult);
        const recovered = JSON.parse((await snapshot()).body);
        assert.deepEqual(recovered.publicationSequences.status, [1]);
        assert.deepEqual(recovered.provenance.status, {
          sourceId: "orders",
          epoch: "example-1",
          sourceEntityId: "order-1",
        });
        app.apply({ ...command, commandId: "c2", status: "paid" });
        app.pause();
        app.close();
        app = undefined;
        await service.close();
        service = await start("replacement.db");
        app = new OrderStore(appPath, config);
        assert.equal((await dispatchOnce(app, bearer)).kind, "paused");
        const replaced = await snapshot();
        assert.equal(replaced.status, 200);
        assert.deepEqual(JSON.parse(replaced.body).data, {});
        assert.equal(JSON.parse(replaced.body).version, 0);
        assert.equal(app.inspect().outbox[1].state, "pending");
      } else {
        assert.equal((await dispatchOnce(app, bearer)).kind, "blocked");
        let evidence = JSON.parse(app.inspect().outbox[0].receipt);
        assert.equal(evidence.status, "applied");
        assert.equal(evidence.reason, "memory");
        app.retry(1);
        assert.equal((await dispatchOnce(app, bearer)).kind, "blocked");
        evidence = JSON.parse(app.inspect().outbox[0].receipt);
        assert.equal(evidence.status, "duplicate");
        assert.equal(evidence.reason, "alreadyApplied");
        assert.equal(app.inspect().outbox[0].bytes, originalBytes);
      }
    },
  );

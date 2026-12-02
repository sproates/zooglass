import assert from "node:assert/strict";
import test from "node:test";
import { once } from "node:events";
import { createServer } from "node:net";
import { get } from "node:https";
import { mkdtemp, readFile, rm } from "node:fs/promises";
import { dirname, join } from "node:path";
import { tmpdir } from "node:os";
import WebSocket, { WebSocketServer } from "ws";
import { probe } from "./support/java-publication-probe.js";

import { protectedAuthority } from "./browser/support/protected-authority.js";
import {
  startZooGlassSession,
  type ZooGlassSession,
} from "../src/service/zooglass-session.js";
import type { RuntimeConfiguration } from "../src/service/runtime-contract.js";

async function deliver(
  origin: string,
  bearer: string,
  publication: string,
  requiredField = "value",
) {
  const result = await (
    await probe(origin, { bearer, publication, requiredField })
  ).done;
  return result.kind === "receipt"
    ? {
        ...result,
        receipt: {
          ...JSON.parse(Buffer.from(result.raw, "base64").toString()),
          durable: result.durable,
        },
      }
    : result;
}

for (const storage of ["sqlite", "memory"] as const) {
  test(
    `Java producer uses protected ${storage} ingress and retained receipts`,
    { timeout: 60000 },
    async (t) => {
      const authority = await protectedAuthority(t);
      const directory = await mkdtemp(join(tmpdir(), "java-producer-"));
      t.after(() => rm(directory, { recursive: true, force: true }));
      const reservation = createServer();
      reservation.listen(0, "127.0.0.1");
      await once(reservation, "listening");
      const address = reservation.address();
      assert.ok(address && typeof address !== "string");
      await new Promise<void>((r) => reservation.close(() => r()));
      const origin = `http://127.0.0.1:${address.port}`;
      const bearer = "fixture-operator-token-at-least-32-characters";
      const configuration: RuntimeConfiguration = {
        contractVersion: 2,
        storage,
        maxStreams: 10,
        identityWindow: 2,
        maxHistoryEntries: 10,
        sources: [{ id: "feed", epoch: "run" }],
        views: [
          {
            id: "view",
            fields: {
              value: {
                sourceId: "feed",
                type: "reading",
                mode: "latestBySequence",
              },
              fact: {
                sourceId: "feed",
                type: "reading",
                mode: "activeFacts",
                facts: {
                  revision: "latestFactRevision",
                  maxRetainedFacts: 10,
                  minimumBirthSequence: 1,
                },
              },
            },
          },
        ],
      };
      let service: ZooGlassSession;
      const start = () =>
        startZooGlassSession({
          configuration,
          ...(storage === "sqlite"
            ? { databasePath: join(directory, "store.db") }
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
      t.after(() => service.close());
      const raw =
        ' {"sourceId":"feed","epoch":"run","sourceEntityId":"item","publicationSequence":1,"type":"reading","payload":{"amount":9007199254740993}} ';
      const first = await deliver(origin, bearer, raw);
      assert.equal(first.kind, "receipt");
      if (first.kind !== "receipt") throw new Error("No receipt");
      assert.equal(
        first.receipt.status,
        storage === "sqlite" ? "committed" : "applied",
      );
      assert.equal(first.receipt.durable, storage === "sqlite");
      assert.equal(first.assessment, "passed");
      const refusedField = await deliver(origin, bearer, raw, "fact");
      assert.equal(refusedField.kind, "receipt");
      assert.equal(refusedField.durable, storage === "sqlite");
      assert.equal(refusedField.assessment, "failed");
      const originalFact = first.receipt.targets[0].fields.find(
        (field: { field: string }) => field.field === "fact",
      );
      assert.deepEqual(originalFact, {
        field: "fact",
        status: "rejected",
        reason: "factMetadataRequired",
        changed: false,
      });
      const missingField = await deliver(origin, bearer, raw, "not-configured");
      assert.equal(missingField.assessment, "unknown");
      const duplicate = await deliver(origin, bearer, raw);
      assert.equal(duplicate.kind, "receipt");
      assert.equal(duplicate.durable, storage === "sqlite");
      assert.equal(duplicate.assessment, "passed");
      if (duplicate.kind !== "receipt") throw new Error("No duplicate");
      assert.equal(
        duplicate.receipt.reason,
        storage === "sqlite" ? "alreadyCommitted" : "alreadyApplied",
      );
      assert.equal(duplicate.receipt.version, first.receipt.version);
      const conflict = await deliver(
        origin,
        bearer,
        raw.replace("9007199254740993", "2"),
      );
      assert.equal(conflict.kind, "receipt");
      if (conflict.kind === "receipt")
        assert.equal(conflict.receipt.reason, "identityConflict");
      const refusal = await deliver(
        origin,
        "incorrect-operator-token-of-sufficient-length",
        raw,
      );
      assert.equal(refusal.kind, "unresolved");
      if (refusal.kind === "unresolved") {
        assert.equal(refusal.reason, "ACCESS_REFUSED");
        assert.equal(refusal.mayHaveSent, false);
      }
      if (storage === "sqlite") {
        // Drop only after observing the real service's committed receipt.
        const relay = new WebSocketServer({ host: "127.0.0.1", port: 0 });
        await once(relay, "listening");
        const relayAddress = relay.address();
        assert.ok(typeof relayAddress !== "string");
        const upstreams = new Set<WebSocket>();
        const sentBytes: string[] = [];
        const receipts: string[] = [];
        relay.on("connection", (downstream) => {
          downstream.on("error", () => {});
          const upstream = new WebSocket(
            origin.replace("http:", "ws:") + "/events",
            { headers: { Authorization: `Bearer ${bearer}` } },
          );
          upstreams.add(upstream);
          upstream.on("error", () => downstream.terminate());
          downstream.on("close", () => {
            upstreams.delete(upstream);
            upstream.terminate();
          });
          downstream.on("message", (bytes) => {
            const text = bytes.toString();
            sentBytes.push(text);
            if (upstream.readyState === WebSocket.OPEN) upstream.send(text);
            else upstream.once("open", () => upstream.send(text));
          });
          upstream.on("message", (bytes) => {
            receipts.push(bytes.toString());
            if (receipts.length === 1) downstream.terminate();
            else downstream.send(bytes.toString());
          });
        });
        t.after(async () => {
          for (const ws of relay.clients) ws.terminate();
          for (const ws of upstreams) ws.terminate();
          await new Promise<void>((r) => relay.close(() => r()));
        });
        const second = raw.replace(
          '"publicationSequence":1',
          '"publicationSequence":2',
        );
        const recovered = await deliver(
          `http://127.0.0.1:${relayAddress.port}`,
          bearer,
          second,
        );
        assert.equal(recovered.durable, true);
        assert.equal(recovered.assessment, "passed");
        assert.equal(recovered.kind, "receipt");
        if (recovered.kind === "receipt") {
          assert.equal(recovered.receipt.reason, "alreadyCommitted");
          assert.equal(recovered.attempts, 2);
        }
        assert.deepEqual(sentBytes, [second, second]);
        assert.deepEqual(
          receipts.map((r) => JSON.parse(r).status),
          ["committed", "duplicate"],
        );
        await service.close();
        service = await start();
        const restored = await deliver(origin, bearer, raw);
        assert.equal(restored.kind, "receipt");
        if (restored.kind === "receipt") {
          assert.equal(restored.receipt.reason, "alreadyCommitted");
          assert.equal(restored.receipt.version, first.receipt.version);
        }
      }
      const ca = await readFile(
        join(dirname(authority.store), "certificate.pem"),
      );
      const snapshot = await new Promise<string>((resolve, reject) => {
        const req = get(
          service.baseUrl + "/views/view/item",
          { ca, headers: { Authorization: "Bearer viewer" } },
          (res) => {
            const chunks: Buffer[] = [];
            res.on("data", (c) => chunks.push(c));
            res.on("end", () =>
              res.statusCode === 200
                ? resolve(Buffer.concat(chunks).toString())
                : reject(new Error(`Snapshot ${res.statusCode}`)),
            );
          },
        );
        req.on("error", reject);
        req.setTimeout(5000, () => req.destroy(new Error("Snapshot timeout")));
      });
      // Read numeric tokens with Node's JSON parser, independently of the client.
      const view = JSON.parse(
        snapshot,
        (key: string, value: unknown, context?: { source?: string }) => {
          if (key !== "amount" || typeof value !== "number") return value;
          assert.ok(context && typeof context.source === "string");
          return BigInt(context.source);
        },
      );
      assert.equal(view.viewId, "view");
      assert.equal(view.entityId, "item");
      assert.deepEqual(view.data, { value: { amount: 9007199254740993n } });
      assert.deepEqual(view.provenance, {
        value: { sourceId: "feed", epoch: "run", sourceEntityId: "item" },
      });
      assert.deepEqual(view.publicationSequences, {
        value: [storage === "sqlite" ? 2 : 1],
      });
    },
  );
}

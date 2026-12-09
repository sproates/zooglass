import assert from "node:assert/strict";
import { mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import { get } from "node:https";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import test from "node:test";
import { bearer, execute, java, root, startBroker } from "./kafka-support.js";
import { recordingRelay } from "./kafka-security-support.js";
import { protectedAuthority } from "../browser/support/protected-authority.js";
import {
  startZooGlassSession,
  type ZooGlassSession,
} from "../../src/service/zooglass-session.js";

type StoredInput = {
  record_offset: number;
  state: string;
  publication: string;
  receipt: string | null;
  reason: string | null;
};
async function entries(journal: string): Promise<StoredInput[]> {
  return JSON.parse(
    (
      await execute("python3", [
        "-c",
        "import sqlite3,json,sys; c=sqlite3.connect(sys.argv[1]); c.row_factory=sqlite3.Row; print(json.dumps([dict(r) for r in c.execute('select record_offset,state,cast(publication as text) publication,receipt,reason from entries order by record_offset')]))",
        join(journal, "journal.sqlite"),
      ])
    ).stdout,
  );
}
async function refused(operation: Promise<unknown>) {
  await assert.rejects(operation, (error: unknown) => {
    assert.match(
      (error as { stderr: string }).stderr,
      /Failure: IllegalStateException/,
    );
    return true;
  });
}

// Every case runs the actual CLI, observes Kafka independently and uses real target receipts.
test(
  "Kafka admission and target refusals preserve checkpoint authority",
  { timeout: 180000 },
  async (t) => {
    await execute("python3", [join(root, "artifacts.py"), "--check"]);
    const directory = await mkdtemp(join(tmpdir(), "kafka-refusals-"));
    t.after(() => rm(directory, { recursive: true, force: true }));
    const bootstrap = await startBroker(t);
    const authority = await protectedAuthority(t);
    const ca = await readFile(
      join(dirname(authority.store), "certificate.pem"),
    );

    for (const mode of [
      "memory",
      "missing-field",
      "capacity",
      "revocation",
    ] as const) {
      await t.test(mode, { timeout: 60000 }, async (sub) => {
        const topic = mode + "-" + Date.now(),
          group = topic + "-group";
        const fixture = (command: string) =>
          java("BrokerFixture", [bootstrap, command, topic, group]);
        const metadata = JSON.parse((await fixture("create")).stdout);
        await fixture("populate");
        let operatorPort = 0;
        let service: ZooGlassSession | undefined;
        sub.after(async () => {
          await service?.close();
        });
        async function start(operatorToken = bearer) {
          assert.equal(service, undefined);
          service = await startZooGlassSession({
            configuration: {
              contractVersion: 2,
              storage: mode === "memory" ? "memory" : "sqlite",
              maxStreams: 10,
              identityWindow: 10,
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
                  },
                },
              ],
            },
            ...(mode === "memory"
              ? {}
              : { databasePath: join(directory, mode + ".sqlite") }),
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
              operatorToken,
            },
          });
          operatorPort = Number(new URL(service.operatorBaseUrl!).port);
        }
        async function stop() {
          assert.ok(service);
          await service.close({ requireOrderly: true });
          service = undefined;
        }
        await start();
        // Revocation is a real service handshake, not a synthetic denial from this relay.
        const relay =
          mode === "revocation"
            ? undefined
            : await recordingRelay(sub, operatorPort);
        const config = {
          bootstrap,
          clusterId: metadata.cluster,
          groupId: group,
          origin: relay?.origin ?? `http://127.0.0.1:${operatorPort}`,
          mappingVersion: "1",
          continuityDeclaration:
            "dedicated refusal fixture and continuous target history",
          dedicatedTopicsSinceCreation: true,
          maxRecords: mode === "capacity" ? 1 : 10,
          maxBytes: 1048576,
          receiptBytes: 65536,
          maxStreams: 10,
          topics: [
            {
              name: topic,
              topicId: metadata.topicId,
              sourceId: "feed",
              epoch: "run",
              type: "reading",
              starts: [
                { partition: 0, offset: 0 },
                { partition: 1, offset: 0 },
              ],
              required: [
                {
                  viewId: "view",
                  field: mode === "missing-field" ? "absent" : "value",
                },
              ],
            },
          ],
        };
        const file = join(directory, mode + ".json"),
          journal = join(directory, mode);
        await writeFile(file, JSON.stringify(config));
        const run = (command = "run") =>
          java("KafkaInput", [command, file, journal, "1"]);
        const checkpoints = async () =>
          JSON.parse((await fixture("checkpoint")).stdout);
        async function assertView(amount: bigint, sequence: number) {
          assert.ok(service);
          const text = await new Promise<string>((resolve, reject) => {
            const request = get(
              service!.baseUrl + "/views/view/item",
              { ca, headers: { Authorization: "Bearer viewer" } },
              (response) => {
                let body = "";
                response.on("data", (chunk) => {
                  body += chunk;
                });
                response.on("end", () =>
                  response.statusCode === 200
                    ? resolve(body)
                    : reject(new Error("Snapshot refused")),
                );
              },
            );
            request.on("error", reject);
            request.setTimeout(5000, () =>
              request.destroy(new Error("Snapshot timeout")),
            );
          });
          const view = JSON.parse(
            text,
            (key: string, value: unknown, context?: { source?: string }) => {
              if (key !== "amount" || typeof value !== "number") return value;
              assert.ok(context?.source);
              return BigInt(context.source);
            },
          );
          assert.deepEqual(view.data, { value: { amount } });
          assert.deepEqual(view.publicationSequences, { value: [sequence] });
        }
        await run("init");
        assert.deepEqual(await checkpoints(), { p0: 0, p1: 0 });

        if (mode === "memory" || mode === "missing-field") {
          await refused(run());
          const stored = await entries(journal);
          assert.equal(stored.length, 1);
          assert.equal(stored[0].record_offset, 0);
          assert.equal(stored[0].state, "held");
          assert.equal(stored[0].reason, "REQUIRED_TARGET_EVIDENCE");
          assert.ok(stored[0].receipt);
          const receipt = JSON.parse(stored[0].receipt);
          assert.equal(
            receipt.status,
            mode === "memory" ? "applied" : "committed",
          );
          assert.equal(receipt.reason, mode === "memory" ? "memory" : "sqlite");
          const target = receipt.targets.find(
            (item: { viewId: string; entityId: string }) =>
              item.viewId === "view" && item.entityId === "item",
          );
          assert.ok(target);
          assert.deepEqual(
            target.fields.map((field: { field: string }) => field.field),
            ["value"],
          );
          assert.equal(relay!.sent.length, 1);
          assert.equal(stored[0].publication, relay!.sent[0]);
          await assertView(1n, 1); // An effect alone is not the required durable evidence.
          assert.deepEqual(await checkpoints(), { p0: 0, p1: 0 });
          await refused(run());
          assert.deepEqual(await entries(journal), stored);
          assert.equal(relay!.sent.length, 1);
          assert.deepEqual(await checkpoints(), { p0: 0, p1: 0 });
          return;
        }

        await run();
        await assertView(1n, 1);
        const first = await entries(journal);
        assert.deepEqual(
          first.map((row) => [row.record_offset, row.state]),
          [[0, "resolved"]],
        );
        assert.deepEqual(await checkpoints(), { p0: 1, p1: 0 });
        if (mode === "capacity") {
          await refused(run());
          await refused(run());
          assert.equal(
            relay!.sent.length,
            1,
            "Full journal must stop before publishing the next input",
          );
          assert.deepEqual(await entries(journal), first);
          assert.deepEqual(await checkpoints(), { p0: 1, p1: 0 });
          await assertView(1n, 1);
          return;
        }

        // Rotate the actual service's operator credential while retaining its SQLite store.
        await stop();
        await start("rotated-operator-token-at-least-32-characters");
        await refused(run());
        const held = await entries(journal);
        assert.equal(held.length, 2);
        assert.deepEqual(held[0], first[0]);
        assert.equal(held[1].record_offset, 4);
        assert.equal(held[1].state, "held");
        assert.equal(held[1].reason, "ACCESS_REFUSED");
        assert.equal(held[1].receipt, null);
        assert.deepEqual(await checkpoints(), { p0: 1, p1: 0 });
        await assertView(1n, 1);
        await stop();
        await start();
        await refused(run()); // Restoring access is not permission to retry a durable hold silently.
        assert.deepEqual(await entries(journal), held);
        assert.deepEqual(await checkpoints(), { p0: 1, p1: 0 });
        await run("retry");
        const resolved = await entries(journal);
        assert.equal(resolved[1].publication, held[1].publication);
        assert.equal(resolved[1].state, "resolved");
        assert.equal(JSON.parse(resolved[1].receipt!).status, "committed");
        assert.deepEqual(resolved[0], first[0]);
        await assertView(9007199254740993n, 5);
        assert.deepEqual(await checkpoints(), { p0: 5, p1: 0 });
      });
    }
  },
);

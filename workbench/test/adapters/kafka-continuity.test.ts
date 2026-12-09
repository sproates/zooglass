import assert from "node:assert/strict";
import { mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import { get } from "node:https";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import test from "node:test";
import {
  bearer,
  execute,
  java,
  root,
  rows,
  startBroker,
} from "./kafka-support.js";
import { recordingRelay } from "./kafka-security-support.js";
import { protectedAuthority } from "../browser/support/protected-authority.js";
import { startZooGlassSession } from "../../src/service/zooglass-session.js";

// Compare durable content, including original bytes, bindings and quota, not SQLite file layout.
async function journalState(directory: string) {
  return (
    await execute("python3", [
      "-c",
      `
import sqlite3,json,sys
c=sqlite3.connect('file:'+sys.argv[1]+'?mode=ro',uri=True)
def value(v): return v.hex() if isinstance(v,bytes) else v
print(json.dumps({table:[[value(v) for v in row] for row in c.execute('select * from '+table+' order by 1,2')] for table in ['identity','partitions','bindings','entries']},sort_keys=True))
`,
      join(directory, "journal.sqlite"),
    ])
  ).stdout;
}
async function refused(operation: Promise<unknown>) {
  await assert.rejects(operation, (error: unknown) => {
    assert.equal((error as { code: number }).code, 1);
    assert.match(
      (error as { stderr: string }).stderr,
      /Failure: IllegalStateException/,
    );
    return true;
  });
}

test(
  "Kafka identity and explicit history boundaries",
  { timeout: 180000 },
  async (t) => {
    await execute("python3", [join(root, "artifacts.py"), "--check"]);
    const directory = await mkdtemp(join(tmpdir(), "kafka-continuity-"));
    t.after(() => rm(directory, { recursive: true, force: true }));
    const bootstrap = await startBroker(t);
    const authority = await protectedAuthority(t);
    const ca = await readFile(
      join(dirname(authority.store), "certificate.pem"),
    );

    for (const mode of [
      "recreated-topic",
      "changed-mapping",
      "partition-move",
      "nonzero-start",
    ] as const) {
      await t.test(mode, { timeout: 60000 }, async (sub) => {
        const topic = mode + "-" + Date.now(),
          group = topic + "-group";
        const fixture = (command: string, args: string[] = []) =>
          java("BrokerFixture", [bootstrap, command, topic, group, ...args]);
        const metadata = JSON.parse((await fixture("create")).stdout);
        await fixture(mode === "partition-move" ? "populate-one" : "populate");
        let operatorPort = 0;
        const service = await startZooGlassSession({
          configuration: {
            contractVersion: 2,
            storage: "sqlite",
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
          databasePath: join(directory, mode + ".sqlite"),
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
        });
        operatorPort = Number(new URL(service.operatorBaseUrl!).port);
        sub.after(() => service.close());
        const relay = await recordingRelay(sub, operatorPort);
        const start = mode === "nonzero-start" ? 4 : 0;
        const config = {
          bootstrap,
          clusterId: metadata.cluster,
          groupId: group,
          origin: relay.origin,
          mappingVersion: "1",
          continuityDeclaration:
            "dedicated continuity fixture; earlier history explicitly excluded at configured starts",
          dedicatedTopicsSinceCreation: true,
          maxRecords: 10,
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
                { partition: 0, offset: start },
                { partition: 1, offset: 0 },
              ],
              required: [{ viewId: "view", field: "value" }],
            },
          ],
        };
        const file = join(directory, mode + ".json"),
          journal = join(directory, mode);
        const saveConfig = () => writeFile(file, JSON.stringify(config));
        await saveConfig();
        const run = (command = "run") =>
          java("KafkaInput", [command, file, journal, "1"]);
        const checkpoints = async () =>
          JSON.parse((await fixture("checkpoint")).stdout);
        async function view() {
          const text = await new Promise<string>((resolve, reject) => {
            const request = get(
              service.baseUrl + "/views/view/item",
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
          return JSON.parse(
            text,
            (key: string, value: unknown, context?: { source?: string }) => {
              if (key !== "amount" || typeof value !== "number") return value;
              assert.ok(context?.source);
              return BigInt(context.source);
            },
          );
        }
        async function assertView(amount: bigint, sequence: number) {
          const snapshot = await view();
          assert.deepEqual(snapshot.data, { value: { amount } });
          assert.deepEqual(snapshot.publicationSequences, {
            value: [sequence],
          });
        }

        if (mode === "nonzero-start") {
          assert.deepEqual(JSON.parse((await fixture("bounds")).stdout), {
            beginning: 0,
            end: 6,
          });
        }
        assert.match((await run("init")).stdout, /Earlier history is excluded/);
        assert.deepEqual(await checkpoints(), { p0: start, p1: 0 });
        assert.equal(relay.sent.length, 0);
        assert.deepEqual(await rows(journal), []);
        await run();
        assert.equal(relay.sent.length, 1);
        const stored = await rows(journal);
        assert.deepEqual(
          stored.map((row) => [row.record_offset, row.state]),
          [[start, "resolved"]],
        );
        assert.equal(JSON.parse(stored[0].receipt!).status, "committed");

        if (mode === "nonzero-start") {
          // Offset 0 is still retained. Starting at 4 deliberately omits it, not a retention recovery.
          assert.deepEqual(await checkpoints(), { p0: 5, p1: 0 });
          await assertView(9007199254740993n, 5);
          assert.equal(JSON.parse(relay.sent[0]).publicationSequence, 5);
          const saved = await journalState(journal);
          await run(); // Only the trailing transaction marker remains; it grants no checkpoint authority.
          assert.equal(relay.sent.length, 1);
          assert.equal(await journalState(journal), saved);
          assert.deepEqual(await checkpoints(), { p0: 5, p1: 0 });
          await assertView(9007199254740993n, 5);
          return;
        }

        await assertView(1n, 1);
        assert.deepEqual(await checkpoints(), { p0: 1, p1: 0 });
        const saved = await journalState(journal);
        if (mode === "recreated-topic") {
          const originalPositions = JSON.parse(
            (await fixture("checkpoint-detail")).stdout,
          );
          assert.ok(Number.isInteger(originalPositions[0].leaderEpoch));
          const replacement = JSON.parse((await fixture("recreate")).stdout);
          assert.equal(replacement.cluster, metadata.cluster);
          assert.notEqual(replacement.topicId, metadata.topicId);
          await fixture("populate");
          // Preserve offsets AND epochs: neither missing checkpoints nor epoch loss may explain refusal.
          await fixture("reset-vector", [JSON.stringify(originalPositions)]);
          assert.deepEqual(
            JSON.parse((await fixture("checkpoint-detail")).stdout),
            originalPositions,
          );
        } else if (mode === "changed-mapping") {
          config.mappingVersion = "2";
          config.topics[0].type = "different-reading";
          await saveConfig();
        } else {
          assert.deepEqual(JSON.parse((await fixture("move-entity")).stdout), {
            partition: 1,
            offset: 0,
          });
        }
        for (let attempt = 0; attempt < 2; attempt++) {
          await refused(run());
          assert.equal(
            relay.sent.length,
            1,
            "Refused input must not reach the target",
          );
          assert.equal(await journalState(journal), saved);
          assert.deepEqual(await checkpoints(), { p0: 1, p1: 0 });
          await assertView(1n, 1);
        }
        if (mode === "changed-mapping") {
          config.mappingVersion = "1";
          config.topics[0].type = "reading";
          await saveConfig();
          await run(); // Original mapping still resumes the retained input.
          assert.equal(relay.sent.length, 2);
          assert.deepEqual(await checkpoints(), { p0: 5, p1: 0 });
          await assertView(9007199254740993n, 5);
        }
      });
    }
  },
);

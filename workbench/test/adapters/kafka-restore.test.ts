import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import {
  copyFile,
  mkdir,
  mkdtemp,
  readFile,
  readdir,
  rm,
  writeFile,
  stat,
} from "node:fs/promises";
import { get } from "node:https";
import { tmpdir } from "node:os";
import { basename, dirname, join } from "node:path";
import test from "node:test";
import { recordingRelay } from "./kafka-security-support.js";
import {
  bearer,
  execute,
  java,
  root,
  rows,
  startBroker,
} from "./kafka-support.js";
import { protectedAuthority } from "../browser/support/protected-authority.js";
import {
  startZooGlassSession,
  type ZooGlassSession,
  type ZooGlassSessionOptions,
} from "../../src/service/zooglass-session.js";

async function requireColdFile(file: string) {
  const names = await readdir(dirname(file));
  for (const suffix of ["-wal", "-shm", "-journal"])
    assert.ok(
      !names.includes(basename(file) + suffix),
      "Only closed, checkpointed SQLite files may be copied",
    );
}
async function hash(file: string) {
  return createHash("sha256")
    .update(await readFile(file))
    .digest("hex");
}

test(
  "Kafka coordinated cold restore replays original history while partial restores remain unsafe",
  { timeout: 180000 },
  async (t) => {
    await execute("python3", [join(root, "artifacts.py"), "--check"]);
    const directory = await mkdtemp(join(tmpdir(), "kafka-restore-"));
    let service: ZooGlassSession | undefined;
    t.after(async () => {
      await service?.close();
      await rm(directory, { recursive: true, force: true });
    });
    const bootstrap = await startBroker(t),
      topic = "restore-" + Date.now(),
      group = topic + "-group";
    const fixture = (command: string, args: string[] = []) =>
      java("BrokerFixture", [bootstrap, command, topic, group, ...args]);
    const metadata = JSON.parse((await fixture("create")).stdout);
    await fixture("populate");
    const authority = await protectedAuthority(t);
    let operatorPort = 0;
    const database = join(directory, "runtime.sqlite"),
      journal = join(directory, "journal"),
      journalFile = join(journal, "journal.sqlite");
    const options: ZooGlassSessionOptions = {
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
      databasePath: database,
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
    const start = async () => {
      assert.equal(service, undefined);
      service = await startZooGlassSession(options);
      operatorPort = Number(new URL(service.operatorBaseUrl!).port);
      // Restarts preserve the adapter origin selected by the initial live listener.
      options.protectedAccess!.operatorPort = operatorPort;
    };
    const stop = async () => {
      assert.ok(service);
      await service.close({ requireOrderly: true });
      service = undefined;
    };
    await start();
    const relay = await recordingRelay(t, operatorPort);
    const config = {
      bootstrap,
      clusterId: metadata.cluster,
      groupId: group,
      origin: relay.origin,
      mappingVersion: "1",
      continuityDeclaration:
        "exclusive fixture with operator-coordinated cold backup boundary",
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
            { partition: 0, offset: 0 },
            { partition: 1, offset: 0 },
          ],
          required: [{ viewId: "view", field: "value" }],
        },
      ],
    };
    const file = join(directory, "config.json");
    await writeFile(file, JSON.stringify(config));
    const run = (command = "run") =>
      java("KafkaInput", [command, file, journal, "1"]);
    const checkpoint = async () =>
      JSON.parse((await fixture("checkpoint-detail")).stdout) as {
        partition: number;
        offset: number;
        leaderEpoch: number | null;
      }[];
    const ca = await readFile(
      join(dirname(authority.store), "certificate.pem"),
    );
    async function view() {
      assert.ok(service);
      const text = await new Promise<string>((resolve, reject) => {
        const req = get(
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
        req.on("error", reject);
        req.setTimeout(5000, () => req.destroy(new Error("Snapshot timeout")));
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
      assert.deepEqual(snapshot.publicationSequences, { value: [sequence] });
    }

    await run("init");
    await run();
    await assertView(1n, 1);
    const baselineRows = await rows(journal);
    assert.equal(baselineRows.length, 1);
    assert.equal(baselineRows[0].state, "resolved");
    const savedOffsets = await checkpoint();
    assert.deepEqual(
      savedOffsets.map((p) => p.offset),
      [1, 0],
    );
    const journalPositions = JSON.parse(
      (
        await execute("python3", [
          "-c",
          "import sqlite3,json,sys; c=sqlite3.connect(sys.argv[1]); print(json.dumps(c.execute('select shard,observed_offset,observed_epoch from partitions order by shard').fetchall()))",
          journalFile,
        ])
      ).stdout,
    );
    assert.deepEqual(
      journalPositions,
      savedOffsets.map((p) => [p.partition, p.offset, p.leaderEpoch]),
    );
    await stop();
    const backup = join(directory, "backup"),
      quarantine = join(directory, "quarantine");
    await mkdir(backup);
    await mkdir(quarantine);
    for (const path of [database, journalFile]) await requireColdFile(path);
    await copyFile(database, join(backup, "runtime.sqlite"));
    await copyFile(journalFile, join(backup, "journal.sqlite"));
    await copyFile(file, join(backup, "config.json"));
    const manifest = {
      checkpoints: savedOffsets,
      runtimeConfiguration: options.configuration,
      sha256: {
        runtime: await hash(database),
        journal: await hash(journalFile),
        config: await hash(file),
      },
    };
    await writeFile(join(backup, "manifest.json"), JSON.stringify(manifest));
    const lockIdentity = await stat(join(journal, "owner.lock"));

    await start();
    await run();
    await assertView(9007199254740993n, 5);
    assert.equal(relay.sent.length, 2);
    const originalPublication = relay.sent[1];
    assert.deepEqual(
      (await checkpoint()).map((p) => p.offset),
      [5, 0],
    );
    await stop();
    for (const path of [database, journalFile]) await requireColdFile(path);
    await copyFile(database, join(quarantine, "runtime.sqlite"));
    await copyFile(journalFile, join(quarantine, "journal.sqlite"));

    async function restore(name: "runtime" | "journal", destination: string) {
      assert.equal(
        service,
        undefined,
        "Restore requires the target to be stopped",
      );
      await requireColdFile(destination);
      const source = join(backup, name + ".sqlite");
      assert.equal(await hash(source), manifest.sha256[name]);
      assert.equal(await hash(file), manifest.sha256.config);
      await copyFile(source, destination);
    }
    // Negative demonstration only: matching journal/broker cannot detect target rollback.
    await restore("runtime", database);
    await start();
    await run();
    assert.equal(relay.sent.length, 2);
    await assertView(1n, 1);
    assert.deepEqual(
      (await checkpoint()).map((p) => p.offset),
      [5, 0],
    );
    await stop();

    // Matching old stores alone are insufficient when Kafka still points beyond their proof.
    await restore("runtime", database);
    await restore("journal", journalFile);
    await start();
    await assert.rejects(run(), (error: unknown) => {
      assert.match(
        (error as { stderr: string }).stderr,
        /Failure: IllegalStateException/,
      );
      return true;
    });
    assert.equal(relay.sent.length, 2);
    assert.deepEqual(await rows(journal), baselineRows);
    await assertView(1n, 1);
    await stop();

    // Administrative reset is allowed only inside this fenced, coordinated restoration.
    const epoch = savedOffsets[0].leaderEpoch;
    await fixture("reset", ["1", ...(epoch === null ? [] : [String(epoch)])]);
    assert.deepEqual(await checkpoint(), savedOffsets);
    const restoredLock = await stat(join(journal, "owner.lock"));
    assert.equal(restoredLock.ino, lockIdentity.ino);
    assert.equal(restoredLock.dev, lockIdentity.dev);
    await start();
    await run();
    assert.equal(relay.sent.length, 3);
    assert.equal(
      relay.sent[2],
      originalPublication,
      "Reconstruction must reuse the original identity and bytes",
    );
    await assertView(9007199254740993n, 5);
    assert.deepEqual(
      (await checkpoint()).map((p) => p.offset),
      [5, 0],
    );
    const recovered = await rows(journal);
    assert.deepEqual(recovered[0], baselineRows[0]);
    assert.deepEqual(
      recovered.map((row) => [row.record_offset, row.state]),
      [
        [0, "resolved"],
        [4, "resolved"],
      ],
    );

    // A matching backup is insufficient once its original Kafka history is gone.
    await stop();
    await restore("runtime", database);
    await restore("journal", journalFile);
    assert.equal((await fixture("truncate", ["5"])).stdout.trim(), "5");
    await fixture("reset", ["1", ...(epoch === null ? [] : [String(epoch)])]);
    assert.deepEqual(await checkpoint(), savedOffsets);
    await start();
    await assert.rejects(run(), (error: unknown) => {
      assert.match(
        (error as { stderr: string }).stderr,
        /Failure: IllegalStateException/,
      );
      return true;
    });
    assert.equal(
      relay.sent.length,
      3,
      "Expired input must not be replaced or skipped",
    );
    assert.deepEqual(await rows(journal), baselineRows);
    assert.deepEqual(await checkpoint(), savedOffsets);
    await assertView(1n, 1);
  },
);

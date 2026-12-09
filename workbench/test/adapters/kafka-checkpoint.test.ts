import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { once } from "node:events";
import { mkdtemp, rm, writeFile, readFile } from "node:fs/promises";
import { get } from "node:https";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import test from "node:test";
import {
  checkpointRelay,
  type CheckpointFault,
} from "./kafka-checkpoint-relay.js";
import { recordingRelay } from "./kafka-security-support.js";
import {
  bearer,
  classpath,
  execute,
  java,
  root,
  rows,
  startBroker,
} from "./kafka-support.js";
import { protectedAuthority } from "../browser/support/protected-authority.js";
import { startZooGlassSession } from "../../src/service/zooglass-session.js";

test(
  "Kafka reconciles saved resolution across a blocked commit and a lost successful reply",
  { timeout: 180000 },
  async (t) => {
    await execute("python3", [join(root, "artifacts.py"), "--check"]);
    const directory = await mkdtemp(join(tmpdir(), "kafka-checkpoint-"));
    t.after(() => rm(directory, { recursive: true, force: true }));
    const relay = await checkpointRelay(t);
    relay.target(await startBroker(t, relay.port));
    const bootstrap = `127.0.0.1:${relay.port}`;
    const authority = await protectedAuthority(t);
    let operatorPort = 0;
    const modes: CheckpointFault[] = ["before-commit", "lost-response"];
    const service = await startZooGlassSession({
      configuration: {
        contractVersion: 2,
        storage: "sqlite",
        maxStreams: 10,
        identityWindow: 10,
        maxHistoryEntries: 10,
        sources: modes.map((id) => ({ id, epoch: "run" })),
        views: modes.map((id) => ({
          id,
          fields: {
            value: { sourceId: id, type: "reading", mode: "latestBySequence" },
          },
        })),
      },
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
    });
    operatorPort = Number(new URL(service.operatorBaseUrl!).port);
    t.after(() => service.close());
    const publications = await recordingRelay(t, operatorPort);
    const ca = await readFile(
      join(dirname(authority.store), "certificate.pem"),
    );

    for (const mode of modes)
      await t.test(mode, { timeout: 60000 }, async (sub) => {
        const topic = mode + "-" + Date.now(),
          group = topic + "-group";
        const fixture = (command: string) =>
          java("BrokerFixture", [bootstrap, command, topic, group]);
        const metadata = JSON.parse((await fixture("create")).stdout);
        await fixture("populate-one");
        const config = {
          bootstrap,
          clusterId: metadata.cluster,
          groupId: group,
          origin: publications.origin,
          mappingVersion: "1",
          continuityDeclaration:
            "fresh checkpoint fixture with continuous target history",
          dedicatedTopicsSinceCreation: true,
          maxRecords: 10,
          maxBytes: 1048576,
          receiptBytes: 65536,
          maxStreams: 10,
          topics: [
            {
              name: topic,
              topicId: metadata.topicId,
              sourceId: mode,
              epoch: "run",
              type: "reading",
              starts: [
                { partition: 0, offset: 0 },
                { partition: 1, offset: 0 },
              ],
              required: [{ viewId: mode, field: "value" }],
            },
          ],
        };
        const file = join(directory, mode + ".json"),
          journal = join(directory, mode);
        await writeFile(file, JSON.stringify(config));
        await java("KafkaInput", ["init", file, journal, "1"]);
        const before = publications.sent.length;
        const witnessed = relay.arm(mode);
        const child = spawn(
          "java",
          [
            "--enable-native-access=ALL-UNNAMED",
            "-XX:-UseBASE64Intrinsics",
            "-cp",
            classpath,
            "io.zooglass.kafka.KafkaInput",
            "run",
            file,
            journal,
            "1",
          ],
          { env: { ...process.env, ZOOGLASS_OPERATOR_TOKEN: bearer } },
        );
        const closed = once(child, "close");
        child.stdout.resume();
        let errors = "";
        child.stderr.on("data", (chunk) => {
          errors += chunk;
        });
        sub.after(async () => {
          child.kill("SIGKILL");
          await closed;
          relay.disarm();
        });
        const deadline = AbortSignal.timeout(20000);
        await Promise.race([
          witnessed,
          closed.then(() => {
            throw new Error(
              "Adapter exited before checkpoint boundary: " + errors,
            );
          }),
          once(deadline, "abort").then(() => {
            throw new Error("Checkpoint boundary deadline");
          }),
        ]);
        // The relay has withheld the selected frame; kill before client timeout/retry can finish.
        assert.equal(child.kill("SIGKILL"), true);
        const [code, signal] = await closed;
        assert.equal(code, null);
        assert.equal(signal, "SIGKILL");
        relay.disarm();
        assert.equal(publications.sent.length, before + 1);
        assert.deepEqual(JSON.parse(publications.sent[before]), {
          sourceId: mode,
          epoch: "run",
          sourceEntityId: "item",
          publicationSequence: 1,
          type: "reading",
          payload: { amount: 1 },
        });
        const entries = await rows(journal);
        assert.equal(entries.length, 1);
        assert.equal(entries[0].state, "resolved");
        assert.equal(entries[0].record_offset, 0);
        const receipt = JSON.parse(entries[0].receipt!);
        assert.equal(receipt.status, "committed");
        const observed = async () =>
          JSON.parse(
            (
              await execute("python3", [
                "-c",
                "import sqlite3,json,sys; c=sqlite3.connect(sys.argv[1]); print(json.dumps(c.execute('select observed_offset from partitions order by shard').fetchall()))",
                join(journal, "journal.sqlite"),
              ])
            ).stdout,
          );
        assert.deepEqual(await observed(), [[0], [0]]);
        assert.deepEqual(JSON.parse((await fixture("checkpoint")).stdout), {
          p0: mode === "before-commit" ? 0 : 1,
          p1: 0,
        });

        await java("KafkaInput", ["run", file, journal, "1"]);
        assert.equal(
          publications.sent.length,
          before + 1,
          "Recovery must not republish resolved input",
        );
        assert.deepEqual(
          await rows(journal),
          entries,
          "Saved receipt must remain unchanged",
        );
        assert.deepEqual(await observed(), [[1], [0]]);
        assert.deepEqual(JSON.parse((await fixture("checkpoint")).stdout), {
          p0: 1,
          p1: 0,
        });
        const snapshot = await new Promise<string>((resolve, reject) => {
          const request = get(
            `${service.baseUrl}/views/${mode}/item`,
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
            request.destroy(new Error("Snapshot deadline")),
          );
        });
        const view = JSON.parse(snapshot);
        assert.deepEqual(view.publicationSequences, { value: [1] });
        assert.deepEqual(view.data, { value: { amount: 1 } });
      });
  },
);

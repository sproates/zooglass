import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { once } from "node:events";
import { mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import { get } from "node:https";
import { dirname, join } from "node:path";
import { tmpdir } from "node:os";
import test from "node:test";
import WebSocket, { WebSocketServer } from "ws";
import { protectedAuthority } from "../browser/support/protected-authority.js";
import { startZooGlassSession } from "../../src/service/zooglass-session.js";

import {
  execute,
  root,
  classpath,
  bearer,
  java,
  rows,
  startBroker,
} from "./kafka-support.js";

test(
  "Kafka journal, mapping and fixture contracts consume prepared classes",
  { timeout: 60000 },
  async () => {
    await execute("python3", [join(root, "artifacts.py"), "--check"]);
    await execute("python3", [join(root, "test/artifacts_test.py")]);
    const result = await java("journal.JournalContractTest", []);
    assert.match(result.stdout, /passed/i);
    assert.match(
      result.stdout,
      /Kafka admission process-death boundary passed/,
    );
    assert.match((await java("MappingContractTest", [])).stdout, /passed/i);
    assert.match((await java("TopicReadinessTest", [])).stdout, /passed/i);
  },
);

test(
  "Kafka keeps checkpoint authority across an observed commit and adapter process death",
  { timeout: 180000 },
  async (t) => {
    await execute("python3", [join(root, "artifacts.py"), "--check"]);
    const directory = await mkdtemp(join(tmpdir(), "kafka-input-"));
    t.after(() => rm(directory, { recursive: true, force: true }));
    const bootstrap = await startBroker(t);
    const topic = "input-" + Date.now();
    const group = topic + "-group";
    const broker = (
      command: string,
      suffix: string[] = [],
      selectedGroup = group,
    ) =>
      java("BrokerFixture", [
        bootstrap,
        command,
        topic,
        selectedGroup,
        ...suffix,
      ]);
    const metadata = JSON.parse((await broker("create")).stdout);
    await broker("populate");
    const authority = await protectedAuthority(t);
    let operatorPort = 0;
    const service = await startZooGlassSession({
      configuration: {
        contractVersion: 2,
        storage: "sqlite",
        maxStreams: 10,
        identityWindow: 10,
        maxHistoryEntries: 10,
        sources: [
          { id: "feed", epoch: "run" },
          { id: "held-feed", epoch: "run" },
        ],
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
                sourceId: "held-feed",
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
    const relay = new WebSocketServer({ host: "127.0.0.1", port: 0 });
    await once(relay, "listening");
    const address = relay.address();
    assert.ok(typeof address !== "string");
    const upstreams = new Set<WebSocket>();
    const publications: string[] = [];
    const receipts: string[] = [];
    let drop = true;
    let committed!: () => void;
    const observedCommit = new Promise<void>((resolve) => {
      committed = resolve;
    });
    relay.on("connection", (downstream) => {
      const upstream = new WebSocket(`ws://127.0.0.1:${operatorPort}/events`, {
        headers: { Authorization: `Bearer ${bearer}` },
      });
      upstreams.add(upstream);
      downstream.on("error", () => {});
      upstream.on("error", () => downstream.terminate());
      downstream.on("close", () => {
        upstreams.delete(upstream);
        upstream.terminate();
      });
      downstream.on("message", (bytes) => {
        const text = bytes.toString();
        publications.push(text);
        if (upstream.readyState === WebSocket.OPEN) upstream.send(text);
        else upstream.once("open", () => upstream.send(text));
      });
      upstream.on("message", (bytes) => {
        receipts.push(bytes.toString());
        if (drop) {
          committed();
        } else downstream.send(bytes.toString());
      });
    });
    t.after(async () => {
      for (const socket of relay.clients) socket.terminate();
      for (const socket of upstreams) socket.terminate();
      await new Promise<void>((resolve) => relay.close(() => resolve()));
    });
    const config = {
      bootstrap,
      clusterId: metadata.cluster,
      groupId: group,
      origin: `http://127.0.0.1:${address.port}`,
      mappingVersion: "1",
      continuityDeclaration:
        "fresh dedicated fixture and unchanged runtime store",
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
    const configFile = join(directory, "config.json"),
      journal = join(directory, "journal");
    await writeFile(configFile, JSON.stringify(config));
    const run = (command = "run", file = configFile, store = journal) =>
      java("KafkaInput", [command, file, store, "1"]);
    await run("init");
    assert.deepEqual(JSON.parse((await broker("checkpoint")).stdout), {
      p0: 0,
      p1: 0,
    });
    const doomed = spawn(
      "java",
      [
        "--enable-native-access=ALL-UNNAMED",
        "-XX:-UseBASE64Intrinsics",
        "-cp",
        classpath,
        "io.zooglass.kafka.KafkaInput",
        "run",
        configFile,
        journal,
        "1",
      ],
      { env: { ...process.env, ZOOGLASS_OPERATOR_TOKEN: bearer } },
    );
    let errors = "";
    doomed.stderr.on("data", (chunk) => {
      errors += chunk;
    });
    doomed.stdout.resume();
    const dead = once(doomed, "close");
    t.after(() => {
      if (doomed.exitCode === null) doomed.kill("SIGKILL");
    });
    await Promise.race([
      observedCommit,
      dead.then(() => {
        throw new Error("Adapter exited before receipt: " + errors);
      }),
    ]);
    assert.equal(JSON.parse(receipts[0]).status, "committed");
    doomed.kill("SIGKILL");
    await dead;
    drop = false;
    assert.equal((await rows(journal))[0].state, "pending");
    assert.deepEqual(JSON.parse((await broker("checkpoint")).stdout), {
      p0: 0,
      p1: 0,
    });
    await run();
    assert.equal(publications[0], publications[1]);
    assert.equal(JSON.parse(receipts[1]).reason, "alreadyCommitted");
    // Recovery resolves the first input before the same finite run consumes the next visible record.
    assert.deepEqual(JSON.parse((await broker("checkpoint")).stdout), {
      p0: 5,
      p1: 0,
    });
    assert.deepEqual(
      (await rows(journal)).map((row) => [row.record_offset, row.state]),
      [
        [0, "resolved"],
        [4, "resolved"],
      ],
    );
    assert.equal(publications.length, 3);
    await run(); // The remaining transaction-control marker grants no checkpoint authority.
    assert.deepEqual(JSON.parse((await broker("checkpoint")).stdout), {
      p0: 5,
      p1: 0,
    });
    assert.equal(publications.length, 3);

    const heldConfig = structuredClone(config);
    heldConfig.groupId = group + "-held";
    heldConfig.topics[0].sourceId = "held-feed";
    heldConfig.topics[0].required = [{ viewId: "view", field: "fact" }];
    const heldFile = join(directory, "held.json"),
      heldJournal = join(directory, "held");
    await writeFile(heldFile, JSON.stringify(heldConfig));
    await run("init", heldFile, heldJournal);
    await assert.rejects(run("run", heldFile, heldJournal));
    const held = (await rows(heldJournal))[0];
    assert.equal(held.state, "held");
    assert.equal(held.reason, "REQUIRED_TARGET_EVIDENCE");
    assert.ok(held.receipt);
    assert.deepEqual(
      JSON.parse((await broker("checkpoint", [], heldConfig.groupId)).stdout),
      { p0: 0, p1: 0 },
    );
    const count = publications.length;
    await assert.rejects(run("run", heldFile, heldJournal));
    assert.equal(publications.length, count);
    await assert.rejects(run("retry", heldFile, heldJournal));
    assert.equal(publications.at(-1), publications[count - 1]);
    assert.equal((await rows(heldJournal))[0].state, "held");

    const ca = await readFile(
      join(dirname(authority.store), "certificate.pem"),
    );
    const snapshot = await new Promise<string>((resolve, reject) => {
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
    assert.match(snapshot, /"amount":9007199254740993/);
    const parsed = JSON.parse(snapshot);
    assert.deepEqual(parsed.publicationSequences, { value: [5] });
    const unchanged = publications.length;
    await broker("reset", ["0"]);
    await assert.rejects(run());
    assert.equal(publications.length, unchanged);
    await broker("policy");
    await assert.rejects(run("retry", heldFile, heldJournal));
    assert.equal(publications.length, unchanged);
  },
);

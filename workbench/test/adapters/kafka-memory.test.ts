import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { once } from "node:events";
import { mkdtemp, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import test from "node:test";
import WebSocket, { WebSocketServer } from "ws";
import {
  bearer,
  classpath,
  execute,
  java,
  root,
  rows,
  startBroker,
} from "./kafka-support.js";

test(
  "Kafka blocked delivery stays within a qualified heap despite a larger full-inventory backlog",
  { timeout: 180000 },
  async (t) => {
    await execute("python3", [join(root, "artifacts.py"), "--check"]);
    const directory = await mkdtemp(join(tmpdir(), "kafka-memory-"));
    t.after(() => rm(directory, { recursive: true, force: true }));
    const bootstrap = await startBroker(t);
    const prefix = "memory-" + Date.now(),
      group = prefix + "-group";
    const fixture = (command: string) =>
      java("BacklogFixture", [bootstrap, command, prefix, group]);
    const metadata = JSON.parse((await fixture("create")).stdout) as {
      cluster: string;
      topics: { name: string; topicId: string }[];
    };
    const populated = JSON.parse((await fixture("populate")).stdout);
    assert.deepEqual(populated, { records: 6144, valueBytes: 201326592 });

    // A controlled unavailable receipt boundary, not a replacement ZooGlass runtime.
    const sink = new WebSocketServer({ host: "127.0.0.1", port: 0 });
    await once(sink, "listening");
    const address = sink.address();
    assert.ok(typeof address !== "string");
    const publications: string[] = [];
    sink.on("connection", (socket) => {
      socket.on("error", () => {});
      socket.on("message", (bytes) => {
        publications.push(bytes.toString());
      });
    });
    t.after(async () => {
      for (const socket of sink.clients) socket.terminate();
      await new Promise<void>((resolve) => sink.close(() => resolve()));
    });
    const config = {
      bootstrap,
      clusterId: metadata.cluster,
      groupId: group,
      origin: `http://127.0.0.1:${address.port}`,
      mappingVersion: "1",
      continuityDeclaration: "fresh dedicated memory qualification",
      dedicatedTopicsSinceCreation: true,
      maxRecords: 100,
      maxBytes: 1048576,
      receiptBytes: 65536,
      maxStreams: 12,
      topics: metadata.topics.map((topic, index) => ({
        ...topic,
        sourceId: `feed-${index}`,
        epoch: "run",
        type: "reading",
        starts: Array.from({ length: 4 }, (_, partition) => ({
          partition,
          offset: 0,
        })),
        required: [{ viewId: "view", field: "value" }],
      })),
    };
    const file = join(directory, "config.json"),
      journal = join(directory, "journal");
    await writeFile(file, JSON.stringify(config));
    await java("KafkaInput", ["init", file, journal, "1"]);
    async function assertBrokerUnchanged() {
      const observations = JSON.parse((await fixture("observe")).stdout) as {
        topic: string;
        partition: number;
        checkpoint: number;
        end: number;
      }[];
      assert.deepEqual(
        observations,
        metadata.topics.flatMap((topic) =>
          Array.from({ length: 4 }, (_, partition) => ({
            topic: topic.name,
            partition,
            checkpoint: 0,
            end: 512,
          })),
        ),
      );
    }
    await assertBrokerUnchanged();

    async function probe(mode: string) {
      const child = spawn(
        "java",
        [
          "-Xms16m",
          "-Xmx64m",
          "-XX:+ExitOnOutOfMemoryError",
          "--enable-native-access=ALL-UNNAMED",
          "-XX:-UseBASE64Intrinsics",
          "-cp",
          classpath,
          "io.zooglass.kafka.BlockedMemoryProbe",
          mode,
          file,
          journal,
        ],
        { env: { ...process.env, ZOOGLASS_OPERATOR_TOKEN: bearer } },
      );
      let stdout = "",
        stderr = "",
        timedOut = false;
      child.stdout.on("data", (chunk) => {
        stdout += chunk;
      });
      child.stderr.on("data", (chunk) => {
        stderr += chunk;
      });
      const done = once(child, "close");
      const deadline = setTimeout(() => {
        timedOut = true;
        child.kill("SIGKILL");
      }, 45000);
      t.after(() => {
        if (child.exitCode === null) child.kill("SIGKILL");
      });
      try {
        const [code, signal] = await done;
        assert.equal(timedOut, false, `Probe deadline: ${mode}\n${stderr}`);
        assert.equal(signal, null);
        return { code, stdout, stderr };
      } finally {
        clearTimeout(deadline);
      }
    }
    const blocked = await probe("blocked");
    assert.equal(blocked.code, 0, blocked.stderr);
    const measurement = JSON.parse(blocked.stdout);
    assert.ok(measurement.maximumHeapBytes <= 64 * 1024 * 1024);
    assert.ok(measurement.sampledPeakHeapBytes > 0);
    assert.ok(measurement.sampledPeakHeapBytes <= measurement.maximumHeapBytes);
    assert.ok(measurement.elapsedMs >= 15000);
    assert.equal(publications.length, 3);
    assert.equal(
      new Set(publications).size,
      1,
      "Retries must preserve publication bytes",
    );
    assert.equal(JSON.parse(publications[0]).type, "reading");
    const entries = await rows(journal);
    assert.equal(entries.length, 1);
    assert.equal(entries[0].record_offset, 0);
    assert.equal(entries[0].state, "held");
    assert.equal(entries[0].receipt, null);
    await assertBrokerUnchanged();
    assert.ok(
      [...sink.clients].every((socket) => socket.readyState !== WebSocket.OPEN),
      "Adapter connections must close",
    );
    t.diagnostic(
      JSON.stringify({
        backlogValueBytes: populated.valueBytes,
        ...measurement,
      }),
    );

    const control = await probe("retain-backlog");
    assert.notEqual(control.code, 0);
    assert.match(control.stdout, /Retained 256 records \/ 8388608 value bytes/);
    assert.match(
      control.stdout + control.stderr,
      /Terminating due to java.lang.OutOfMemoryError: Java heap space/,
    );
    await assertBrokerUnchanged();
    assert.deepEqual(await rows(journal), entries);
  },
);

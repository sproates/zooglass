import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { once } from "node:events";
import { mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import type { TestContext } from "node:test";
import { mixedAdapterInputs, releaseService } from "../release/mixed-inputs.js";
import { startRabbitFixture } from "./rabbitmq-support.js";
import { RabbitFixtureCleanup } from "./rabbitmq-fixture-process.js";
import { receiptRelay } from "./kafka-orders-support.js";
import {
  bearer,
  classpath,
  execute,
  java,
  root,
  startBroker,
} from "./kafka-support.js";

export async function mixedExample(t: TestContext) {
  const cleanup = new RabbitFixtureCleanup(t);
  return cleanup.acquiring(async () => {
    const selected = await releaseService();
    if (selected) {
      const verifyAdapters = await mixedAdapterInputs();
      // Registered first: verify identities after every owned resource is closed.
      cleanup.after(async () => {
        await selected.verify();
        await verifyAdapters();
      }, 60000);
    }
    await execute("python3", [join(root, "artifacts.py"), "--check"], {
      timeout: 15000,
      signal: cleanup.signal,
    });
    const example = resolve("../examples/mixed-orders");
    const read = async (name: string) =>
      JSON.parse(await readFile(join(example, name), "utf8"));
    const configuration = await read("zooglass.json");
    const rabbitConfig = await read("rabbitmq.example.json");
    assert.deepEqual(rabbitConfig.limits, {
      maxRecords: 1000,
      maxBytes: 16777216,
      receiptBytes: 4096,
      maxStreams: 1000,
    });
    const rabbit = await startRabbitFixture(cleanup, "payment", "sqlite", {
      configuration,
      adapter: rabbitConfig,
    });
    const config = await read("kafka.example.json");
    const inputs = await read("inputs.json");
    const directory = await mkdtemp(join(tmpdir(), "mixed-orders-"));
    await cleanup.after(() => rm(directory, { recursive: true, force: true }));
    const context = {
      after: (fn: () => void | Promise<void>) => cleanup.after(fn),
    };
    const bootstrap = await startBroker(context);
    const group = "mixed-example-" + Date.now();
    const broker = (command: string, args: string[] = []) =>
      java("BrokerFixture", [bootstrap, command, "orders", group, ...args]);
    const identity = JSON.parse((await broker("create-one")).stdout);
    config.clusterId = identity.cluster;
    config.topics[0].topicId = identity.topicId;
    const relay = await receiptRelay(context, rabbit.operatorPort);
    Object.assign(config, { bootstrap, groupId: group, origin: relay.origin });
    const file = join(directory, "kafka.json"),
      journal = join(directory, "journal");
    await writeFile(file, JSON.stringify(config));
    const args = (command: string) => [command, file, journal, "1"];
    await java("KafkaInput", args("init"));
    return {
      rabbit,
      relay,
      run: () => java("KafkaInput", args("run")),
      async emit(index: number) {
        const input = inputs[index];
        if (input.source === "kafka")
          return Number(
            (
              await broker("emit", [
                input.entity,
                JSON.stringify(input.payload),
              ])
            ).stdout.trim(),
          );
        await rabbit.publishBytes(
          Buffer.from(
            JSON.stringify({
              entityId: input.entity,
              revision: input.revision,
              payload: input.payload,
            }),
          ),
        );
        return undefined;
      },
      async checkpoint() {
        return Number((await broker("checkpoint-one")).stdout.trim());
      },
      async entries(): Promise<
        { state: string; publication: string; receipt: string | null }[]
      > {
        return JSON.parse(
          (
            await execute("python3", [
              "-c",
              "import sqlite3,json,sys; c=sqlite3.connect('file:'+sys.argv[1]+'?mode=ro',uri=True); c.row_factory=sqlite3.Row; print(json.dumps([dict(r) for r in c.execute('select state,cast(publication as text) publication,receipt from entries order by record_offset')]))",
              join(journal, "journal.sqlite"),
            ])
          ).stdout,
        );
      },
      launch() {
        cleanup.signal.throwIfAborted();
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
        let error = "";
        child.stdout.resume();
        child.stderr.on("data", (chunk) => {
          error = (error + chunk).slice(-8192);
        });
        const done = once(child, "close");
        cleanup.after(async () => {
          if (child.exitCode === null && child.signalCode === null)
            child.kill("SIGKILL");
          await done;
        });
        return { child, done, error: () => error };
      },
    };
  });
}

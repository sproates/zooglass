import assert from "node:assert/strict";
import { spawn, execFile } from "node:child_process";
import { once } from "node:events";
import { createServer } from "node:net";
import { join, resolve, delimiter } from "node:path";
import { promisify } from "node:util";
import type { TestContext } from "node:test";

export const execute = promisify(execFile);
export const root = resolve("../adapters/kafka");
export const classpath = [
  "target/classes",
  "target/test-classes",
  "target/dependency/*",
]
  .map((p) => join(root, p))
  .join(delimiter);
export const bearer = "fixture-operator-token-at-least-32-characters";
export async function port() {
  const server = createServer();
  server.listen(0, "127.0.0.1");
  await once(server, "listening");
  const address = server.address();
  assert.ok(address && typeof address !== "string");
  await new Promise<void>((resolve) => server.close(() => resolve()));
  return address.port;
}
export async function java(name: string, args: string[]) {
  return execute(
    "java",
    [
      "--enable-native-access=ALL-UNNAMED",
      "-XX:-UseBASE64Intrinsics",
      "-cp",
      classpath,
      `io.zooglass.kafka.${name}`,
      ...args,
    ],
    {
      timeout: 45000,
      env: { ...process.env, ZOOGLASS_OPERATOR_TOKEN: bearer },
      maxBuffer: 1024 * 1024,
    },
  );
}
export async function rows(directory: string) {
  const { stdout } = await execute("python3", [
    "-c",
    "import sqlite3,json,sys; c=sqlite3.connect(sys.argv[1]); c.row_factory=sqlite3.Row; print(json.dumps([dict(r) for r in c.execute('select record_offset,state,receipt,reason from entries order by record_offset')]))",
    join(directory, "journal.sqlite"),
  ]);
  return JSON.parse(stdout) as {
    record_offset: number;
    state: string;
    receipt: string | null;
    reason: string | null;
  }[];
}

export async function startBroker(
  t: Pick<TestContext, "after">,
  advertisedPort?: number,
) {
  const fixture = spawn("python3", [
    join(root, "test/broker.py"),
    String(await port()),
    ...(advertisedPort === undefined ? [] : [String(advertisedPort)]),
  ]);
  let fixtureErrors = "";
  fixture.stderr.on("data", (chunk) => {
    fixtureErrors += chunk;
  });
  const fixtureDone = once(fixture, "close");
  t.after(async () => {
    fixture.stdin.end();
    const [code] = await fixtureDone;
    assert.equal(code, 0, fixtureErrors);
  });
  return await new Promise<string>((resolve, reject) => {
    let output = "";
    const timer = setTimeout(() => {
      fixture.kill("SIGTERM");
      reject(new Error("Broker fixture readiness timeout"));
    }, 75000);
    fixture.stdout.on("data", (chunk) => {
      output += chunk;
      if (output.includes("\n")) {
        clearTimeout(timer);
        resolve(JSON.parse(output.split("\n")[0]).bootstrap);
      }
    });
    fixture.once("close", (code) => {
      clearTimeout(timer);
      reject(
        new Error(`Broker exited before readiness (${code}): ${fixtureErrors}`),
      );
    });
  });
}

import assert from "node:assert/strict";
import { execFile, spawn } from "node:child_process";
import { once } from "node:events";
import { promisify } from "node:util";
import { resolve, delimiter } from "node:path";
export const token = "fixture-operator-token-at-least-32-characters";
export const raw =
  ' {"sourceId":"feed","epoch":"run","sourceEntityId":"item","publicationSequence":1,"type":"reading","payload":{"amount":9007199254740993}} ';
export const classpath = [
  "target/test-classes",
  "target/classes",
  "target/dependency/*",
]
  .map((p) => resolve("../clients/java", p))
  .join(delimiter);

export async function checkPrepared() {
  await promisify(execFile)("python3", [
    resolve("../clients/java/artifacts.py"),
    "--check",
  ]);
}

export async function probe(
  origin: string,
  options: {
    maxBytes?: number;
    attempts?: number;
    step?: number;
    episode?: number;
    bearer?: string;
    publication?: string;
    requiredField?: string;
  } = {},
) {
  await checkPrepared();
  const child = spawn(
    "java",
    [
      "-cp",
      classpath,
      "io.zooglass.client.DeliveryProbe",
      origin,
      options.bearer ?? token,
      String(options.maxBytes ?? 1048576),
      String(options.attempts ?? 3),
      String(options.step ?? 1000),
      String(options.episode ?? 5000),
      options.requiredField ?? "value",
    ],
    { stdio: ["pipe", "pipe", "pipe"] },
  );
  let stdout = "",
    stderr = "";
  child.stdout.on("data", (data) => {
    stdout += data;
  });
  child.stderr.on("data", (data) => {
    stderr += data;
  });
  const timer = setTimeout(() => child.kill("SIGKILL"), 15000);
  child.stdin.on("error", () => {});
  const done = once(child, "close").then(([code]) => {
    clearTimeout(timer);
    assert.equal(code, 0, stderr);
    return JSON.parse(stdout) as {
      kind: string;
      attempts: number;
      reason?: string;
      mayHaveSent?: boolean;
      raw: string;
      durable: boolean;
      assessment: string;
      processingFailure?: boolean;
    };
  });
  child.stdin.write(
    Buffer.from(options.publication ?? raw).toString("base64") + "\n",
  );
  return { child, done };
}

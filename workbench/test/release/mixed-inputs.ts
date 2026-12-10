import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { execFile } from "node:child_process";
import { readFile } from "node:fs/promises";
import { isAbsolute, join, resolve } from "node:path";
import { promisify } from "node:util";

const execute = promisify(execFile);
const digest = async (file: string) =>
  createHash("sha256")
    .update(await readFile(file))
    .digest("hex");

/** An explicit release selection must identify the bytes the session launches. */
export async function releaseService(env: NodeJS.ProcessEnv = process.env) {
  const jar = env.ZOOGLASS_RELEASE_JAR;
  const pin = env.ZOOGLASS_RELEASE_JAR_SHA256;
  if (jar === undefined && pin === undefined) return undefined;
  assert.ok(jar && isAbsolute(jar), "Release JAR must be absolute");
  assert.ok(
    pin && /^[0-9a-f]{64}$/.test(pin) && pin.length === 64,
    "Release JAR SHA-256 must be 64 lowercase hex characters",
  );
  const directory = env.ZOOGLASS_PREPARED_SERVICE;
  assert.ok(
    directory && isAbsolute(directory),
    "Release checks require an absolute prepared service directory",
  );
  const verify = async () => {
    assert.equal(await digest(jar), pin, "Release JAR changed or mismatched");
    assert.equal(
      await digest(join(directory, "target/zooglass.jar")),
      pin,
      "Executed service JAR differs from release candidate",
    );
  };
  await verify();
  return { directory, verify };
}

/** Existing preparation manifests cover adapter classes, dependencies and sources. */
export async function mixedAdapterInputs(repository = resolve("..")) {
  const manifests = ["kafka", "rabbitmq"].map((adapter) => ({
    root: join(repository, "adapters", adapter),
    manifest: join(repository, "adapters", adapter, "target/prepared.json"),
  }));
  const pins = await Promise.all(
    manifests.map(({ manifest }) => digest(manifest)),
  );
  const verify = async () => {
    for (const [index, input] of manifests.entries()) {
      assert.equal(
        await digest(input.manifest),
        pins[index],
        "Adapter preparation identity changed during release check",
      );
      await execute("python3", [join(input.root, "artifacts.py"), "--check"], {
        timeout: 15000,
      });
      assert.equal(await digest(input.manifest), pins[index]);
    }
  };
  await verify();
  return verify;
}

import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { fileURLToPath } from "node:url";
import { createHash } from "node:crypto";
import { mkdir, mkdtemp, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import test from "node:test";
import { mixedAdapterInputs, releaseService } from "./mixed-inputs.js";

const hash = (value: string) =>
  createHash("sha256").update(value).digest("hex");

test("release selection refuses missing, relative, mismatched and changed executed bytes", async (t) => {
  const directory = await mkdtemp(join(tmpdir(), "mixed-release-inputs-"));
  t.after(() => rm(directory, { recursive: true, force: true }));
  await mkdir(join(directory, "target"));
  const jar = join(directory, "candidate.jar");
  const copied = join(directory, "target/zooglass.jar");
  await writeFile(jar, "candidate");
  await writeFile(copied, "candidate");
  const env = {
    ZOOGLASS_RELEASE_JAR: jar,
    ZOOGLASS_RELEASE_JAR_SHA256: hash("candidate"),
    ZOOGLASS_PREPARED_SERVICE: directory,
  };
  assert.equal(await releaseService({}), undefined);
  for (const invalid of [
    { ...env, ZOOGLASS_RELEASE_JAR: undefined },
    { ...env, ZOOGLASS_RELEASE_JAR: "relative.jar" },
    { ...env, ZOOGLASS_RELEASE_JAR: join(directory, "missing.jar") },
    { ...env, ZOOGLASS_RELEASE_JAR_SHA256: undefined },
    { ...env, ZOOGLASS_RELEASE_JAR_SHA256: hash("different") },
    { ...env, ZOOGLASS_RELEASE_JAR_SHA256: hash("candidate") + "\n" },
    { ...env, ZOOGLASS_PREPARED_SERVICE: undefined },
    { ...env, ZOOGLASS_PREPARED_SERVICE: "relative" },
  ])
    await assert.rejects(releaseService(invalid));
  const selected = await releaseService(env);
  assert.ok(selected);
  await writeFile(copied, "development snapshot");
  await assert.rejects(selected.verify(), /Executed service JAR/);
  await assert.rejects(releaseService(env), /Executed service JAR/);
  await writeFile(copied, "candidate");
  await writeFile(jar, "changed source");
  await assert.rejects(selected.verify(), /Release JAR/);
});

test("adapter pins reject manifest replacement and stale executed artifacts", async (t) => {
  const directory = await mkdtemp(join(tmpdir(), "mixed-adapter-inputs-"));
  t.after(() => rm(directory, { recursive: true, force: true }));
  for (const adapter of ["kafka", "rabbitmq"]) {
    const root = join(directory, "adapters", adapter);
    await mkdir(join(root, "target"), { recursive: true });
    await writeFile(join(root, "target/prepared.json"), "prepared identity");
    // Stand-in verifier demonstrates the real --check command is executed on
    // both sides of the run, independently of an unchanged manifest hash.
    await writeFile(
      join(root, "artifacts.py"),
      "from pathlib import Path\nimport sys\nassert sys.argv[1:] == ['--check']\nassert not Path(__file__).with_name('stale').exists()\n",
    );
  }
  const verify = await mixedAdapterInputs(directory);
  const rabbit = join(directory, "adapters/rabbitmq");
  await writeFile(join(rabbit, "stale"), "changed class");
  await assert.rejects(verify());
  await rm(join(rabbit, "stale"));
  await verify();
  await writeFile(join(rabbit, "target/prepared.json"), "new identity");
  await assert.rejects(verify(), /preparation identity changed/);
});

test("actual mixed scenario rejects invalid release selection before fixture startup", () => {
  const env = { ...process.env };
  delete env.NODE_TEST_CONTEXT;
  const result = spawnSync(
    process.execPath,
    ["--import", "tsx", "--test", "test/adapters/mixed-orders.test.ts"],
    {
      cwd: fileURLToPath(new URL("../..", import.meta.url)),
      env: {
        ...env,
        ZOOGLASS_RELEASE_JAR: "relative-candidate.jar",
        ZOOGLASS_RELEASE_JAR_SHA256: hash("candidate"),
        ZOOGLASS_PREPARED_SERVICE: "/must-not-fall-back-to-a-development-build",
      },
      encoding: "utf8",
      timeout: 10000,
    },
  );
  assert.equal(result.error, undefined);
  assert.equal(result.status, 1);
  assert.match(result.stdout + result.stderr, /Release JAR must be absolute/);
});

import assert from "node:assert/strict";
import { execFile } from "node:child_process";
import { mkdtemp, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { promisify } from "node:util";
import test from "node:test";

// Invoke the actual test entry point with invalid inputs: rejection must precede
// TLS/Java/Docker work, not silently select the default prepared service.
test("HA interoperability rejects invalid artifact selection before startup", async () => {
  const directory = await mkdtemp(join(tmpdir(), "ha-artifact-selection-"));
  try {
    const jar = join(directory, "candidate.jar");
    await writeFile(jar, "candidate bytes");
    const cases = [
      {
        path: "relative.jar",
        hash: "a".repeat(64),
        reason: /path must be absolute/,
      },
      {
        path: jar,
        hash: "a".repeat(64),
        reason: /differs from pinned SHA-256/,
      },
      {
        path: jar,
        hash: "a".repeat(64) + "\n",
        reason: /64 lowercase hexadecimal/,
      },
      { path: jar, hash: undefined, reason: /requires both path and SHA-256/ },
    ];
    for (const entry of cases) {
      const environment = { ...process.env, ZOOGLASS_SERVICE_JAR: entry.path };
      delete environment.NODE_TEST_CONTEXT;
      delete environment.ZOOGLASS_SERVICE_SHA256;
      if (entry.hash !== undefined)
        environment.ZOOGLASS_SERVICE_SHA256 = entry.hash;
      await assert.rejects(
        promisify(execFile)(
          process.execPath,
          [
            "--import",
            "tsx",
            "--test",
            fileURLToPath(new URL("./client.test.ts", import.meta.url)),
          ],
          {
            cwd: fileURLToPath(new URL("../../", import.meta.url)),
            env: environment,
            timeout: 10000,
          },
        ),
        (error: unknown) => {
          const failure = error as Error & {
            stdout?: string;
            stderr?: string;
            code?: number;
          };
          assert.equal(failure.code, 1);
          assert.match(
            (failure.stdout ?? "") + (failure.stderr ?? ""),
            entry.reason,
          );
          return true;
        },
      );
    }
  } finally {
    await rm(directory, { recursive: true, force: true });
  }
});

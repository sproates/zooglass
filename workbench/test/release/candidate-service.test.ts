import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { access, mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import test from "node:test";
import { isolatedReleaseService } from "./candidate-service.js";

const pin = createHash("sha256").update("candidate bytes").digest("hex");

test("release artifact isolation rejects absent, partial and malformed selection", async () => {
  for (const environment of [
    {},
    { ZOOGLASS_RELEASE_JAR: "/missing.jar" },
    { ZOOGLASS_RELEASE_JAR_SHA256: pin },
    { ZOOGLASS_RELEASE_JAR: "relative.jar", ZOOGLASS_RELEASE_JAR_SHA256: pin },
    {
      ZOOGLASS_RELEASE_JAR: "/missing.jar",
      ZOOGLASS_RELEASE_JAR_SHA256: pin + "\n",
    },
  ])
    await assert.rejects(isolatedReleaseService(environment));
});

test("release artifact isolation detects replacement and cleans its private copy on failure", async () => {
  const directory = await mkdtemp(join(tmpdir(), "release-copy-check-"));
  const candidate = join(directory, "candidate.jar");
  await writeFile(candidate, "candidate bytes");
  try {
    await assert.rejects(
      isolatedReleaseService({
        ZOOGLASS_RELEASE_JAR: candidate,
        ZOOGLASS_RELEASE_JAR_SHA256: "0".repeat(64),
      }),
      /supplied pin/,
    );
    const isolated = await isolatedReleaseService({
      ZOOGLASS_RELEASE_JAR: candidate,
      ZOOGLASS_RELEASE_JAR_SHA256: pin,
    });
    await writeFile(
      join(isolated.serviceDirectory, "target/zooglass.jar"),
      "changed copy",
    );
    assert.equal(await readFile(candidate, "utf8"), "candidate bytes");
    await assert.rejects(isolated.verify(), /Executed candidate changed/);
    await assert.rejects(isolated.close(), /Executed candidate changed/);
    await assert.rejects(access(isolated.serviceDirectory), { code: "ENOENT" });
  } finally {
    await rm(directory, { recursive: true, force: true });
  }
});

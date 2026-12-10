import assert from "node:assert/strict";
import test from "node:test";
import { createHash } from "node:crypto";
import { mkdtemp, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import {
  serviceIdentity,
  verifyServiceIdentity,
} from "../src/ha-cases/prepared.js";

const digest = (bytes: string) =>
  createHash("sha256").update(bytes).digest("hex");

test("HA preparation selects and verifies the exact explicitly pinned candidate", async (t) => {
  const directory = await mkdtemp(join(tmpdir(), "ha-prepared-"));
  t.after(() => rm(directory, { recursive: true, force: true }));
  const path = join(directory, "candidate service.jar");
  await writeFile(path, "candidate bytes");
  const pin = digest("candidate bytes");
  const identity = await serviceIdentity({
    ZOOGLASS_RELEASE_JAR: path,
    ZOOGLASS_RELEASE_JAR_SHA256: pin,
  });
  assert.deepEqual(identity, { path, sha256: pin });
  await verifyServiceIdentity(identity);
});

test("HA preparation rejects incomplete or malformed overrides without snapshot fallback", async () => {
  const pin = digest("candidate bytes");
  for (const environment of [
    { ZOOGLASS_RELEASE_JAR: "/candidate.jar" },
    { ZOOGLASS_RELEASE_JAR_SHA256: pin },
    { ZOOGLASS_RELEASE_JAR: "" },
    { ZOOGLASS_RELEASE_JAR_SHA256: "" },
    { ZOOGLASS_RELEASE_JAR: "", ZOOGLASS_RELEASE_JAR_SHA256: pin },
    { ZOOGLASS_RELEASE_JAR: "candidate.jar", ZOOGLASS_RELEASE_JAR_SHA256: pin },
    { ZOOGLASS_RELEASE_JAR: "/candidate.jar", ZOOGLASS_RELEASE_JAR_SHA256: "" },
    {
      ZOOGLASS_RELEASE_JAR: "/candidate.jar",
      ZOOGLASS_RELEASE_JAR_SHA256: "bad",
    },
    {
      ZOOGLASS_RELEASE_JAR: "/candidate.jar",
      ZOOGLASS_RELEASE_JAR_SHA256: pin.toUpperCase(),
    },
  ])
    await assert.rejects(
      serviceIdentity(environment),
      /requires an absolute path/,
    );
});

test("HA preparation rejects a wrong pin or absent explicit candidate", async (t) => {
  const directory = await mkdtemp(join(tmpdir(), "ha-prepared-"));
  t.after(() => rm(directory, { recursive: true, force: true }));
  const path = join(directory, "candidate.jar");
  await writeFile(path, "candidate bytes");
  await assert.rejects(
    serviceIdentity({
      ZOOGLASS_RELEASE_JAR: path,
      ZOOGLASS_RELEASE_JAR_SHA256: digest("other bytes"),
    }),
    /differs from its pinned SHA-256/,
  );
  await rm(path);
  await assert.rejects(
    serviceIdentity({
      ZOOGLASS_RELEASE_JAR: path,
      ZOOGLASS_RELEASE_JAR_SHA256: digest("candidate bytes"),
    }),
    { code: "ENOENT" },
  );
});

test("HA post-case identity verification detects replacement and removal", async (t) => {
  const directory = await mkdtemp(join(tmpdir(), "ha-prepared-"));
  t.after(() => rm(directory, { recursive: true, force: true }));
  const path = join(directory, "candidate.jar");
  await writeFile(path, "candidate bytes");
  const identity = await serviceIdentity({
    ZOOGLASS_RELEASE_JAR: path,
    ZOOGLASS_RELEASE_JAR_SHA256: digest("candidate bytes"),
  });
  await writeFile(path, "replacement bytes");
  await assert.rejects(
    verifyServiceIdentity(identity),
    /differs from its pinned SHA-256/,
  );
  await rm(path);
  await assert.rejects(verifyServiceIdentity(identity), { code: "ENOENT" });
});

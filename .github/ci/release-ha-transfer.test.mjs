import assert from "node:assert/strict";
import test from "node:test";
import {
  mkdtemp,
  mkdir,
  writeFile,
  readFile,
  rm,
  symlink,
} from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { createHash } from "node:crypto";
import {
  roots,
  manifestPath,
  recordTransfer,
  verifyTransfer,
} from "./release-ha-transfer.mjs";
import { requiredResultErrors } from "./selection.mjs";

const source = "a".repeat(40);
async function fixture(t) {
  const root = await mkdtemp(join(tmpdir(), "release-transfer-"));
  t.after(() => rm(root, { recursive: true, force: true }));
  for (const path of roots) {
    await mkdir(join(root, path), { recursive: true });
    await writeFile(join(root, path, "manifest.json"), "{}\n");
  }
  return root;
}

test("candidate transfer binds both closed trees, source and externally retained pin", async (t) => {
  const root = await fixture(t);
  const pin = await recordTransfer(root, source);
  assert.equal(
    await verifyTransfer(root, source, pin),
    createHash("sha256").update("{}\n").digest("hex"),
  );
  await assert.rejects(
    verifyTransfer(root, "b".repeat(40), pin),
    /source or schema/,
  );
  await assert.rejects(
    verifyTransfer(root, source, "b".repeat(64)),
    /differs from pin/,
  );
  await assert.rejects(
    verifyTransfer(root, source, ""),
    /Invalid transfer pin/,
  );
  await assert.rejects(
    verifyTransfer(root, source, pin + "\n"),
    /Invalid transfer pin/,
  );
  const path = join(root, roots[0], "manifest.json");
  await writeFile(path, "changed");
  await assert.rejects(verifyTransfer(root, source, pin), /inventory mismatch/);
  await writeFile(path, "{}\n");
  await writeFile(join(root, roots[0], "unexpected"), "extra");
  await assert.rejects(verifyTransfer(root, source, pin), /inventory mismatch/);
  await rm(join(root, roots[0], "unexpected"));
  await rm(path);
  await assert.rejects(verifyTransfer(root, source, pin), /Empty transfer/);
});

test("candidate transfer rejects links and malformed pinned metadata", async (t) => {
  const root = await fixture(t);
  await symlink(
    join(root, roots[1], "manifest.json"),
    join(root, roots[0], "linked"),
  );
  await assert.rejects(recordTransfer(root, source), /Symlink/);
  await rm(join(root, roots[0], "linked"));
  await recordTransfer(root, source);
  const path = join(root, manifestPath);
  const manifest = JSON.parse(await readFile(path, "utf8"));
  manifest.extra = true;
  const bytes = JSON.stringify(manifest);
  await writeFile(path, bytes);
  await assert.rejects(
    verifyTransfer(
      root,
      source,
      createHash("sha256").update(bytes).digest("hex"),
    ),
    /schema/,
  );
});

test("snapshot HA is required only without Java; candidate HA cannot waive Java", () => {
  for (const core of [false, true])
    for (const java of [false, true]) {
      assert.equal(
        requiredResultErrors(
          { core, java },
          {},
          { "ha-faults": { any: ["core"], unless: ["java"] } },
        ).length,
        Number(core && !java),
      );
      assert.equal(
        requiredResultErrors({ core, java }, {}, { java: ["java"] }).length,
        Number(java),
      );
    }
  assert.throws(
    () => requiredResultErrors({}, {}, { job: { any: ["core"] } }),
    /Invalid required-job/,
  );
});

test("candidate HA follows successful Java preparation and consumes pinned artifacts without rebuilding", async () => {
  const java = await readFile(
    new URL("../workflows/zooglass.yml", import.meta.url),
    "utf8",
  );
  const downstream = java.split("\n  candidate-ha:\n")[1];
  assert.ok(downstream);
  assert.match(downstream, /needs: test-and-build/);
  assert.doesNotMatch(downstream.split("    steps:")[0], /\bif:/);
  assert.match(downstream, /needs.test-and-build.outputs.transfer-sha256/);
  assert.match(downstream, /release-ha-transfer.mjs verify/);
  assert.match(downstream, /releases\/ha_qualification.py.*--prepared-sha256/);
  assert.match(
    downstream,
    /prepare-ha-fault-agent.py --service-jar.*--service-sha256.*--output/,
  );
  assert.doesNotMatch(downstream, /prepare_candidate|prepare:service|mvnw/);
  const workbench = await readFile(
    new URL("../workflows/workbench.yml", import.meta.url),
    "utf8",
  );
  assert.match(
    workbench,
    /ha-faults:\n    if: fromJSON\(inputs.plan\).core && !fromJSON\(inputs.plan\).java/,
  );
  assert.ok(
    workbench.includes('"ha-faults":{"any":["core"],"unless":["java"]}'),
  );
  const top = await readFile(
    new URL("../workflows/ci.yml", import.meta.url),
    "utf8",
  );
  assert.ok(top.includes('"java":["java"]'));
});

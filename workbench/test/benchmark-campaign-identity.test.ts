import assert from "node:assert/strict";
import test, { type TestContext } from "node:test";
import { mkdtemp, mkdir, writeFile, symlink, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import {
  installedDependenciesHash,
  treeHash,
} from "../src/benchmark/campaign/identity.js";
import {
  startupFailure,
  startupOutcome,
} from "../src/benchmark/campaign/model.js";

test(
  "installed dependency edits change identity even with an unchanged package lock",
  { skip: process.platform === "win32" },
  async (t) => {
    const dir = await mkdtemp(join(tmpdir(), "zooglass-frozen-deps-"));
    t.after(() => rm(dir, { recursive: true, force: true }));
    const root = join(dir, "node_modules");
    await mkdir(join(root, ".bin"), { recursive: true });
    const code = join(root, "runtime.js");
    await writeFile(code, "original");
    await symlink("../runtime.js", join(root, ".bin", "runtime"));
    const before = await treeHash(root);
    await writeFile(code, "same lockfile; different executable bytes");
    assert.notEqual(await treeHash(root), before);
    await symlink(dir, join(root, "escaped"));
    await assert.rejects(treeHash(root), /leaves the frozen tree/);
  },
);

async function installedClient(t: TestContext) {
  const checkout = await mkdtemp(join(tmpdir(), "zooglass-client-deps-"));
  t.after(() => rm(checkout, { recursive: true, force: true }));
  const workbench = join(checkout, "workbench");
  const modules = join(workbench, "node_modules");
  const client = join(checkout, "clients/node");
  const link = join(modules, "@zooglass/node");
  await mkdir(join(modules, "@zooglass"), { recursive: true });
  await mkdir(join(client, "dist"), { recursive: true });
  await mkdir(join(client, "src"));
  await mkdir(join(client, "node_modules/tool"), { recursive: true });
  await writeFile(join(workbench, "package-lock.json"), "{}");
  await writeFile(join(client, "package-lock.json"), "{}");
  await symlink("../../../clients/node", link);
  return { checkout, workbench, modules, client, link };
}

test(
  "campaign seals the linked client's executable, source, manifest and installed dependencies",
  {
    skip: process.platform === "win32",
  },
  async (t) => {
    const { workbench, modules, client } = await installedClient(t);
    const inputs = [
      "dist/lossless.js",
      "src/lossless.ts",
      "package.json",
      "node_modules/tool/cli.js",
    ];
    for (const input of inputs)
      await writeFile(join(client, input), "original");
    await assert.rejects(treeHash(modules), /leaves the frozen tree/);
    const before = await installedDependenciesHash(workbench);
    for (const input of inputs) {
      const file = join(client, input);
      await writeFile(file, "edited");
      assert.notEqual(
        await installedDependenciesHash(workbench),
        before,
        input,
      );
      await writeFile(file, "original");
    }
    assert.equal(await installedDependenciesHash(workbench), before);
  },
);

test(
  "only the exact repository client link is admitted and its own tree cannot escape",
  {
    skip: process.platform === "win32",
  },
  async (t) => {
    const { checkout, workbench, modules, client, link } =
      await installedClient(t);
    const alias = join(modules, "unrelated");
    await symlink(client, alias);
    await assert.rejects(
      installedDependenciesHash(workbench),
      /leaves the frozen tree/,
    );
    await rm(alias);
    const nested = join(client, "dist/escape");
    await symlink(workbench, nested);
    await assert.rejects(
      installedDependenciesHash(workbench),
      /leaves the frozen tree/,
    );
    await rm(nested);
    const impostor = join(checkout, "different-client");
    await mkdir(impostor);
    await rm(link);
    await symlink(impostor, link);
    await assert.rejects(
      installedDependenciesHash(workbench),
      /must resolve to this checkout/,
    );
  },
);

test("replacement eligibility requires OS evidence of service spawn failure", () => {
  assert.equal(
    startupOutcome(
      startupFailure(
        Object.assign(new Error("launch"), {
          code: "EAGAIN",
          syscall: "spawn java",
        }),
      ),
    ),
    "infrastructure",
  );
  assert.equal(
    startupOutcome(startupFailure(new Error("spawn java EAGAIN"))),
    "correctness",
  );
  assert.equal(
    startupOutcome(
      startupFailure(
        Object.assign(new Error("read"), { code: "ENOENT", syscall: "open" }),
      ),
    ),
    "correctness",
  );
});

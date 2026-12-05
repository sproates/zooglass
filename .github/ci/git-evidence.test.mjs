import test from "node:test";
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { mkdtempSync, mkdirSync, writeFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, dirname } from "node:path";
import { gitEvidence } from "./git-evidence.mjs";

function fixture(t) {
  const root = mkdtempSync(join(tmpdir(), "ci-git-evidence-"));
  t.after(() => rmSync(root, { recursive: true, force: true }));
  const git = (...args) =>
    execFileSync("git", args, {
      cwd: root,
      encoding: "utf8",
      stdio: ["ignore", "pipe", "pipe"],
    }).trim();
  const put = (path, content) => {
    mkdirSync(dirname(join(root, path)), { recursive: true });
    writeFileSync(join(root, path), content);
  };
  git("init", "-q");
  git("config", "user.name", "Fixture");
  git("config", "user.email", "fixture@example.invalid");
  put(".github/workflows/ci.yml", "qualified fixture\n");
  put("old module.ts", "export const old = 1;\n");
  git("add", ".");
  git("commit", "-qm", "base");
  const base = git("rev-parse", "HEAD");
  mkdirSync(join(root, "docs"));
  git("mv", "old module.ts", "docs/moved.md");
  git("commit", "-qm", "rename into docs");
  const head = git("rev-parse", "HEAD");
  const tree = git("rev-parse", `${head}^{tree}`);
  const commit = (tree, ...parents) =>
    git(
      "commit-tree",
      tree,
      ...parents.flatMap((p) => ["-p", p]),
      "-m",
      "synthetic merge fixture",
    );
  const merge = commit(tree, base, head);
  return {
    root,
    git,
    put,
    base,
    head,
    tree,
    merge,
    commit,
    read: gitEvidence(root),
  };
}

test("local object diff includes both rename names without changing the checkout", (t) => {
  const f = fixture(t);
  const before = f.git("rev-parse", "HEAD");
  assert.deepEqual(f.read(f.base, f.head, f.merge), {
    commit: { sha: f.merge, parents: [{ sha: f.base }, { sha: f.head }] },
    paths: ["docs/moved.md", "old module.ts"],
  });
  assert.equal(f.git("rev-parse", "HEAD"), before);
  assert.equal(f.git("status", "--porcelain"), "");
});

test("tested-merge differences are included even when absent from the PR head diff", (t) => {
  const f = fixture(t);
  f.put("workbench/package.json", '{"scripts":{}}\n');
  f.git("add", ".");
  const merge = f.commit(f.git("write-tree"), f.base, f.head);
  assert.deepEqual(f.read(f.base, f.head, merge).paths, [
    "docs/moved.md",
    "old module.ts",
    "workbench/package.json",
  ]);
});

test("policy drift and mismatched or missing merge objects refuse evidence", (t) => {
  const f = fixture(t);
  f.put(".github/workflows/ci.yml", "unqualified fixture\n");
  f.git("add", ".");
  const changed = f.commit(f.git("write-tree"), f.base, f.head);
  assert.throws(() => f.read(f.base, f.head, changed), /policy differs/);
  assert.throws(() => f.read(f.head, f.base, f.merge), /does not bind/);
  assert.throws(() => f.read(f.base, f.head, "f".repeat(40)));
  assert.throws(() => f.read("--help", f.head, f.merge), /Git SHA/);
});

test("replacement refs cannot change the evidence read from native object IDs", (t) => {
  const f = fixture(t);
  f.git("replace", f.merge, f.head);
  assert.deepEqual(f.read(f.base, f.head, f.merge).commit.parents, [
    { sha: f.base },
    { sha: f.head },
  ]);
});

test("shallow history and multiple best merge bases are refused", (t) => {
  const f = fixture(t);
  const a = f.commit(f.tree, f.base);
  // Distinct tree keeps the independently rooted siblings distinct.
  const originalTree = f.git("rev-parse", `${f.base}^{tree}`);
  const b = f.commit(originalTree, f.base);
  const c = f.commit(f.tree, a, b);
  const d = f.commit(f.tree, b, a);
  const merge = f.commit(f.tree, c, d);
  assert.throws(() => f.read(c, d, merge), /Ambiguous merge base/);
  writeFileSync(join(f.root, ".git", "shallow"), f.base + "\n");
  assert.throws(() => gitEvidence(f.root), /Complete local Git history/);
});

test("nested checkout paths and diff configuration cannot hide required changes", (t) => {
  const f = fixture(t);
  f.git("config", "diff.relative", "true");
  assert.deepEqual(
    gitEvidence(join(f.root, "docs"))(f.base, f.head, f.merge).paths,
    ["docs/moved.md", "old module.ts"],
  );
  f.git(
    "update-index",
    "--add",
    "--cacheinfo",
    `160000,${f.head},external-module`,
  );
  f.git("commit", "-qm", "add gitlink");
  const head = f.git("rev-parse", "HEAD");
  const merge = f.commit(f.git("rev-parse", `${head}^{tree}`), f.base, head);
  f.git("config", "diff.ignoreSubmodules", "all");
  assert.deepEqual(f.read(f.base, head, merge).paths, [
    "docs/moved.md",
    "external-module",
    "old module.ts",
  ]);
});

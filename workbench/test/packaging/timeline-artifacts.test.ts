import assert from "node:assert/strict";
import { execFileSync, spawnSync } from "node:child_process";
import {
  appendFile,
  cp,
  mkdir,
  mkdtemp,
  rm,
  writeFile,
} from "node:fs/promises";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import test from "node:test";

const root = resolve("../zooglass");
const check = (directory: string) =>
  spawnSync(
    process.execPath,
    ["scripts/check-timeline-artifacts.js", directory],
    { encoding: "utf8" },
  );

test("prepared production and simulation artifacts have separate contents and matching dependency", () => {
  const result = check(root);
  assert.equal(result.status, 0, result.stderr);
});

test("artifact gate rejects leaked classes, stale runtime and dependency drift", async () => {
  const directory = await mkdtemp(join(tmpdir(), "timeline-packaging-"));
  const host = join(
    directory,
    "simulation-host/target/zooglass-simulation.jar",
  );
  try {
    await mkdir(join(directory, "target"), { recursive: true });
    await mkdir(join(directory, "simulation-host/target"), { recursive: true });
    await cp(
      join(root, "simulation-host/target/zooglass-simulation.jar"),
      host,
    );
    await cp(
      join(root, "target/zooglass.jar"),
      join(directory, "target/zooglass.jar"),
    );
    await cp(
      join(root, "target/zooglass-runtime.jar"),
      join(directory, "target/zooglass-runtime.jar"),
    );
    // Alter only the prepared fixture archive; never compile or build Java in tests.
    await appendFile(
      join(directory, "target/zooglass-runtime.jar"),
      Buffer.from([0]),
    );
    assert.match(
      check(directory).stderr,
      /Host embeds freshly prepared runtime/,
    );
    await cp(
      join(root, "target/zooglass-runtime.jar"),
      join(directory, "target/zooglass-runtime.jar"),
    );
    // A divergent dependency must fail even when runtime class bytes still match.
    const divergent = "BOOT-INF/lib/sqlite-jdbc-0.jar";
    await mkdir(join(directory, "BOOT-INF/lib"), { recursive: true });
    await writeFile(join(directory, divergent), "unexpected dependency");
    execFileSync("jar", ["uf", host, divergent], { cwd: directory });
    assert.match(
      check(directory).stderr,
      /Host external dependencies match production versions/,
    );
    await cp(
      join(root, "simulation-host/target/zooglass-simulation.jar"),
      host,
    );
    const runtimeEntry = execFileSync("jar", ["tf", host], { encoding: "utf8" })
      .split(/\r?\n/)
      .find((name) =>
        /^BOOT-INF\/lib\/zooglass-[\w.-]+-runtime\.jar$/.test(name),
      );
    assert.ok(runtimeEntry);
    execFileSync("jar", ["xf", host, runtimeEntry], { cwd: directory });
    execFileSync(
      "jar",
      ["uf", join(directory, "target/zooglass.jar"), runtimeEntry],
      { cwd: directory },
    );
    assert.match(
      check(directory).stderr,
      /Host external dependencies match production versions/,
    );
    await cp(
      join(root, "target/zooglass.jar"),
      join(directory, "target/zooglass.jar"),
    );
    const entry = "BOOT-INF/classes/io/zooglass/simulation/TimelineHost.class";
    execFileSync("jar", ["xf", host, entry], { cwd: directory });
    execFileSync("jar", ["uf", join(directory, "target/zooglass.jar"), entry], {
      cwd: directory,
    });
    assert.match(
      check(directory).stderr,
      /Production artifacts must not contain simulation classes/,
    );
  } finally {
    await rm(directory, { recursive: true, force: true });
  }
});
